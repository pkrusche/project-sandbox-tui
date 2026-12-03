#!/usr/bin/env python3
"""Stand-in for the project-sandbox CLI used by the tests.

Understands just enough of the real CLI: the positional repo, --branch,
--worktree-dir, --agent, --prompt-text, --log, --json-summary, and records the
isolation flags --egress, --vcs-access, --build-proxy, --build-no-proxy and
--build-ca-cert in the session record and JSON summary (``isolation``). Behaviour is
driven by the prompt text: ``sleep:<seconds>``, ``exit:<code>`` and
``ignore-signals`` (ignore SIGINT/SIGTERM) tokens.
Writes a session record the same way project-sandbox does, so the TUI's
session matching is exercised too.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path


def path_for(repo: Path, branch: str, root: str | None) -> Path:
    base = Path(root) if root else repo.parent / f"{repo.name}-workspaces"
    safe = branch.replace("/", "-")
    if "/" in branch:
        safe = f"{safe}-{hashlib.sha256(branch.encode()).hexdigest()[:6]}"
    return base / safe


def main() -> int:
    if sys.argv[1:3] == ["sessions", "stop"]:
        return int(os.environ.get("SBX_FAKE_STOP_EXIT", "0"))
    if sys.argv[1:] == ["--version"]:
        print("project-sandbox 0.5.0")
        return 0
    p = argparse.ArgumentParser()
    p.add_argument("project")
    p.add_argument("base_image", nargs="?")
    p.add_argument("--mount", action="append", default=[])
    p.add_argument("--branch")
    p.add_argument("--worktree-dir")
    p.add_argument("--agent")
    p.add_argument("--prompt-text")
    p.add_argument("--log")
    p.add_argument("--json-summary")
    p.add_argument("--egress", choices=("firewall", "sidecar"))
    p.add_argument("--vcs-access", choices=("full", "read-only", "hidden"))
    p.add_argument("--allow-anthropic", action="store_true")
    p.add_argument("--allow-openai", action="store_true")
    p.add_argument("--allow-destination", action="append", default=[])
    p.add_argument("--persist-agent-history", action="store_true")
    p.add_argument("--caller-id")
    p.add_argument("--build-proxy")
    p.add_argument("--build-no-proxy", action="append", default=[])
    p.add_argument("--build-ca-cert", action="append", default=[])
    args, _unknown = p.parse_known_args()
    if args.build_no_proxy and not args.build_proxy:
        p.error("--build-no-proxy requires --build-proxy")
    isolation = {
        "egress": args.egress,
        "vcs_access": args.vcs_access,
        "build_proxy": args.build_proxy,
        "build_no_proxy": args.build_no_proxy,
        "build_ca_certs": args.build_ca_cert,
    }

    repo = Path(args.project)
    workspace = path_for(repo, args.branch, args.worktree_dir) if args.branch else repo
    feedback_root = None
    review_input = None
    for mount in args.mount:
        parts = dict(item.split("=", 1) for item in mount.split(",") if "=" in item)
        if parts.get("target") == "/run/sbx-feedback":
            feedback_root = Path(parts["source"])
        if parts.get("target") == "/run/sbx-review":
            review_input = Path(parts["source"])
    if review_input and feedback_root:
        control = Path(os.environ["SBX_FAKE_REVIEW_CONTROL"])
        request = json.loads((control / "request.json").read_text())
        entries = json.loads((review_input / "commits.json").read_text())
        state = feedback_root / "output" / "fake-state.json"
        state.write_text(json.dumps(request["state"]))
        subprocess.run(
            [
                sys.executable,
                str(feedback_root / "sbx-report"),
                "--context-dir",
                str(feedback_root),
                "finish",
                "--outcome",
                "success",
                "--summary",
                "Fake review",
                "--state-file",
                str(state),
            ],
            check=True,
        )
        ready = {
            "argv": sys.argv[1:],
            "cwd": os.getcwd(),
            "pid": os.getpid(),
            "entries": entries,
            "patches": [(review_input / entry["patch"]).read_text() for entry in entries],
        }
        (control / "ready.tmp").write_text(json.dumps(ready))
        (control / "ready.tmp").replace(control / "ready.json")
        while not (control / "release").exists():
            time.sleep(0.025)
        return int(request.get("exit", 0))
    context = feedback_root / "context.json" if feedback_root else None
    planning = (
        json.loads(context.read_text()).get("planning_prompt", "")
        if context and context.is_file()
        else ""
    )
    prompt = args.prompt_text or planning
    sleep = float(m.group(1)) if (m := re.search(r"sleep:([\d.]+)", prompt)) else 0.0
    code = int(m.group(1)) if (m := re.search(r"exit:(\d+)", prompt)) else 0
    if "ignore-signals" in prompt:  # simulate a process that won't stop politely
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)

    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    sessions = Path(state) / "project-sandbox" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    sid = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(6).hex()
    record_path = sessions / f"{sid}.json"
    record = {
        "schema_version": 2,
        "session_id": sid,
        "caller_id": args.caller_id,
        "phase": "executing",
        "bookmark": args.branch,
        "container_name": f"project-sandbox-{sid}",
        "project_path": str(repo),
        "workspace_path": str(workspace),
        "agent": args.agent,
        "runtime": "fake",
        "status": "running",
        "pid": os.getpid(),
        "started_at": datetime.now(UTC).isoformat(),
        "ended_at": None,
        "exit_code": None,
        "isolation": isolation,
    }
    record_path.write_text(json.dumps(record))
    print(f"fake project-sandbox: {' '.join(sys.argv[1:])}", flush=True)
    if feedback_root and (match := re.search(r"report:(success|failure|blocked)", prompt)):
        state_args: list[str] = []
        if "report-state:" in prompt:
            state, _ = json.JSONDecoder().raw_decode(prompt.split("report-state:", 1)[1].lstrip())
            state_path = feedback_root / "output" / "fake-state.json"
            state_path.write_text(json.dumps(state))
            state_args = ["--state-file", str(state_path)]
        subprocess.run(
            [
                sys.executable,
                str(feedback_root / "sbx-report"),
                "--context-dir",
                str(feedback_root),
                "finish",
                "--outcome",
                match[1],
                "--summary",
                "Fake task outcome",
                *state_args,
            ],
            check=True,
        )
    try:
        time.sleep(sleep)
    except KeyboardInterrupt:
        code = 130
    outcome = {0: "success", 75: "rate_limited", 124: "timeout", 130: "interrupted"}.get(
        code, "failure"
    )
    if match := re.search(r"launcher-outcome:([a-z_]+)", prompt):
        outcome = match[1]
    if args.log:
        Path(args.log).write_text(f"log for {args.branch}\n")
        Path(args.log).with_suffix(".md").write_text(f"# transcript\n\n{prompt}\n")
    record.update(
        status="completed",
        phase="finished",
        outcome=outcome,
        exit_code=code,
        ended_at=datetime.now(UTC).isoformat(),
    )
    record_path.write_text(json.dumps(record))
    if args.json_summary:
        capture = "captured" if args.branch else "not_applicable"
        if match := re.search(r"capture:(captured|failed|unknown)", prompt):
            capture = match[1]
        config_changes = []
        if "config-change" in prompt:
            config_changes = [
                {"tree": "workspace", "path": ".vscode/tasks.json", "kind": "modified"}
            ]
        cleanup_errors = ["remove sandbox"] if "cleanup-error" in prompt else []
        Path(args.json_summary).write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "session_id": sid,
                    "caller_id": args.caller_id,
                    "container_name": record["container_name"],
                    "workspace_path": str(workspace),
                    "agent": args.agent,
                    "bookmark": args.branch,
                    "exit_code": code,
                    "outcome": outcome,
                    "failure_stage": "build" if "build-error" in prompt else None,
                    "capture": {"status": capture},
                    "config_changes": config_changes,
                    "cleanup_errors": cleanup_errors,
                    "finalization_status": "failed"
                    if cleanup_errors or capture == "failed"
                    else "unknown"
                    if capture == "unknown"
                    else "completed",
                    "isolation": isolation,
                }
            )
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
