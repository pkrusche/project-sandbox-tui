from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, tzinfo
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from project_sandbox_tui.config import Config, from_dict
from project_sandbox_tui.jobs import BusyError, JobManager, JobRecord, status_for_exit
from project_sandbox_tui.sandbox import (
    LaunchSpec,
    SessionRecord,
    pid_alive,
    read_sessions,
    running_by_branch,
)
from project_sandbox_tui.vcs import JjBackend
from tests.conftest import FAKE, jj, wait_for


def sessions_for(repo: Path, branches: list[str]) -> dict[str, SessionRecord]:
    return running_by_branch(read_sessions(), repo, branches, None)


def bg(branch: str, prompt: str) -> LaunchSpec:
    return LaunchSpec(branch=branch, agent="claude", mode="background", prompt_text=prompt)


def test_parallel_sessions_on_fresh_bookmarks(repo: Path) -> None:
    jj(repo, "config", "set", "--repo", 'revset-aliases."immutable_heads()"', "main")
    backend = JjBackend(repo)
    for name in ("first", "second"):
        backend.create_branch(name, "main")
    first, second = JobManager(repo, Config()), JobManager(repo, Config())
    second_spec = LaunchSpec("second", "agent")
    with (
        first.interactive(LaunchSpec("first", "agent"), {}, host=True, argv=["agent"]),
        second.interactive(second_spec, {}, host=True, argv=["agent"]),
    ):
        assert second.running_count() == 2
        with (
            pytest.raises(BusyError, match="second already has a host agent"),
            first.interactive(second_spec, {}, host=True, argv=["agent"]),
        ):
            pass


def test_disable_related_session_protection(repo: Path) -> None:
    jobs = JobManager(repo, from_dict({"project": {"protect_related_sessions": False}}))
    JjBackend(repo).create_branch("alias", "feature/x")
    record = SessionRecord("sid", "", str(repo), "", "bash", "running", os.getpid(), "")
    sessions = {"feature/x": record}
    assert jobs._launch_busy_reason("main", sessions) is None
    assert jobs._launch_busy_reason("alias", sessions) is None
    assert "sid" in (jobs._launch_busy_reason("feature/x", sessions) or "")


@pytest.mark.parametrize("prepared", [False, True], ids=["preparing", "custom-workspace"])
def test_related_external_session_is_repository_scoped(
    repo: Path, tmp_path: Path, prepared: bool
) -> None:
    workspace = str(tmp_path / "alternate" / "feature-x") if prepared else ""
    records = [
        SessionRecord(
            "local",
            "",
            str(repo),
            workspace,
            "bash",
            "running",
            os.getpid(),
            "",
            bookmark="feature/x",
        ),
        SessionRecord(
            "foreign",
            "",
            str(tmp_path),
            workspace,
            "bash",
            "running",
            os.getpid(),
            "",
            bookmark="main",
        ),
    ]
    sessions = running_by_branch(records, repo, ["@", "main", "feature/x"], None)
    assert set(sessions) == {"feature/x"}
    jobs = JobManager(repo, Config())
    assert "descendant" in (jobs._launch_busy_reason("main", sessions) or "")
    assert jobs._launch_busy_reason("main", {}) is None


@pytest.mark.parametrize("mode", ["background", "interactive", "host", "external"])
def test_related_session_blocks_each_launch_mode(
    repo: Path, fake_cfg: Callable[..., Config], mode: str
) -> None:
    jobs = JobManager(repo, fake_cfg())
    session = SessionRecord(
        "sid", "", str(repo), "", "bash", "running", os.getpid(), "", bookmark="feature/x"
    )
    sessions = {"feature/x": session}
    spec = bg("main", "test")
    with pytest.raises(BusyError, match="feature/x.*descendant"):
        if mode == "background":
            jobs.start_background(spec, sessions)
        elif mode == "external":
            jobs.record_external(spec, ["agent"], sessions)
        else:
            with jobs.interactive(spec, sessions, argv=["agent"], host=mode == "host"):
                pass


@pytest.mark.parametrize(
    ("targets", "count"), [(("main", "feature/x"), 1), (("feature/x", "sibling"), 2)]
)
def test_related_reservations_are_serialized(
    repo: Path, fake_cfg: Callable[..., Config], targets: tuple[str, str], count: int
) -> None:
    from threading import Barrier

    from tests.conftest import add_bookmark

    add_bookmark(repo, "sibling", "sibling.txt", "sibling\n")
    cfg = fake_cfg()
    managers = [JobManager(repo, cfg), JobManager(repo, cfg)]
    barrier = Barrier(2)

    def start(index: int) -> bool:
        barrier.wait()
        try:
            managers[index].start_background(bg(targets[index], "sleep:1"), {})
            return True
        except BusyError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(start, range(2))) == count


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (0, "completed"),
        (1, "failed"),
        (124, "timeout"),
        (75, "rate_limited"),
        (130, "interrupted"),
        (-signal.SIGINT, "interrupted"),
        (-signal.SIGTERM, "failed"),
        (None, "orphaned"),
    ],
)
def test_status_for_exit(code: int | None, status: str) -> None:
    assert status_for_exit(code) == status


def test_background_job_lifecycle(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    jobs = JobManager(repo, fake_cfg())
    job = jobs.start_background(bg("main", "sleep:0.5 exit:0"), {})
    assert job.running and jobs.running_count() == 1

    # one sandbox per branch — guarded by our record and by session records
    with pytest.raises(BusyError):
        jobs.start_background(bg("main", "again"), {})
    wait_for(lambda: "main" in sessions_for(repo, ["main"]) or not jobs.jobs["main"].running)

    finished: list = []
    wait_for(lambda: bool(finished.extend(jobs.refresh({})) or finished))
    assert [j.branch for j in finished] == ["main"]
    done = jobs.jobs["main"]
    assert (done.status, done.exit_code) == ("completed", 0)
    assert done.session_id and done.container_name.startswith("project-sandbox-")
    assert Path(done.log_path).read_text() == "log for main\n"
    assert done.output_files()[0].name.endswith(".md")
    assert done.output_files()[0].exists()

    jobs.mark_notified(done)
    assert jobs.refresh({}) == []  # notified once only


def test_failure_and_readoption(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    cfg = fake_cfg()
    first = JobManager(repo, cfg)
    first.start_background(bg("feature/x", "sleep:0.8 exit:3"), {})

    # A fresh manager (TUI restart) adopts the still-running job from disk.
    second = JobManager(repo, cfg)
    assert second.jobs["feature/x"].running
    finished: list = []
    wait_for(lambda: bool(finished.extend(second.refresh({})) or finished))
    job = second.jobs["feature/x"]
    assert (job.status, job.exit_code) == ("failed", 3)  # read from --json-summary

    # Not notified yet → a third start still reports it.
    third = JobManager(repo, cfg)
    assert [j.branch for j in third.refresh({})] == ["feature/x"]
    assert third.clear("feature/x") and "feature/x" not in JobManager(repo, cfg).jobs


def test_cancel_interrupts(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    jobs = JobManager(repo, fake_cfg())
    jobs.start_background(bg("main", "sleep:30"), {})
    wait_for(lambda: "main" in sessions_for(repo, ["main"]))
    assert "sent SIGINT" in jobs.cancel("main", {})
    finished: list = []
    wait_for(lambda: bool(finished.extend(jobs.refresh({})) or finished))
    assert jobs.jobs["main"].status == "interrupted"
    # Once finished, the next press clears the record at once.
    assert "interrupted status cleared" in jobs.cancel("main", {})
    assert "main" not in JobManager(repo, fake_cfg()).jobs
    assert "nothing to cancel" in jobs.cancel("main", {})


def test_busy_from_external_session(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    """A project-sandbox run started outside the TUI also blocks the branch."""
    jobs = JobManager(repo, fake_cfg())
    proc = subprocess.Popen(
        [
            sys.executable,
            str(FAKE),
            str(repo),
            "img",
            "--branch",
            "main",
            "--prompt-text",
            "sleep:30",
        ],
        stdout=subprocess.DEVNULL,
    )
    try:
        wait_for(lambda: "main" in sessions_for(repo, ["main"]))
        sessions = sessions_for(repo, ["main"])
        assert "running project-sandbox session" in (jobs.busy_reason("main", sessions) or "")
        with pytest.raises(BusyError):
            jobs.start_background(bg("main", "x"), sessions)
    finally:
        proc.terminate()
        proc.wait()


def test_interactive_holds_branch(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    jobs = JobManager(repo, fake_cfg())
    spec = LaunchSpec(branch="main", agent="codex")
    with jobs.interactive(spec, {}) as job:
        assert jobs.busy_reason("main", {})
        assert JobManager(repo, fake_cfg()).busy_reason("main", {})  # visible on disk
        job.exit_code = 0
        jobs.refresh({})  # a worker may poll before the context manager finishes
    assert not jobs.busy_reason("main", {})
    assert jobs.jobs["main"].status == "completed"
    assert jobs.refresh({}) == []  # interactive runs don't notify


def test_cancel_escalates_one_step_per_press(
    repo: Path, fake_cfg: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = JobManager(repo, fake_cfg())
    job = jobs.start_background(bg("main", "sleep:30 ignore-signals"), {})
    wait_for(lambda: "main" in sessions_for(repo, ["main"]))
    assert "SIGINT" in jobs.cancel("main", {})
    assert "already requested" in jobs.cancel("main", {})  # double press is debounced
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0.0)
    assert "SIGTERM" in jobs.cancel("main", {})
    assert jobs.jobs["main"].running  # ignored
    message = jobs.cancel("main", {})
    assert "SIGKILL" in message and "record forgotten" in message
    assert "main" not in jobs.jobs and "main" not in JobManager(repo, fake_cfg()).jobs
    # The forgotten child is still reaped, so it does not linger as a zombie.
    wait_for(lambda: jobs.refresh({}) == [] and not pid_alive(job.pid))
    assert not jobs.busy_reason("main", {})


def test_cancel_forgets_unsignallable_records_on_third_press(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from project_sandbox_tui.jobs import _now

    jobs = JobManager(tmp_path, Config())
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0.0)
    jobs.save(JobRecord("topic", LaunchSpec("topic", "claude"), os.getpid(), _now()))
    jobs.save(JobRecord("broken", bg("broken", "go"), 0, _now()))
    assert "stopped from their terminal; x 2 more times" in jobs.cancel("topic", {})
    assert "invalid process id 0; x 2 more times" in jobs.cancel("broken", {})
    assert "x 1 more time forgets" in jobs.cancel("topic", {})
    assert "no process was signalled" in jobs.cancel("topic", {})
    assert set(JobManager(tmp_path, Config()).jobs) == {"broken"}


def test_external_session_closes_when_it_ends(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    jobs = JobManager(repo, fake_cfg())
    spec = LaunchSpec(branch="main", agent="claude")
    jobs.record_external(spec, ["project-sandbox"])
    assert jobs.refresh({}) == [] and jobs.jobs["main"].running  # still building: no session yet

    proc = subprocess.Popen(
        [
            sys.executable,
            str(FAKE),
            str(repo),
            "img",
            "--branch",
            "main",
            "--prompt-text",
            "sleep:0.5",
        ],
        stdout=subprocess.DEVNULL,
    )
    wait_for(lambda: "main" in sessions_for(repo, ["main"]))
    jobs.refresh(sessions_for(repo, ["main"]))
    assert jobs.jobs["main"].session_seen and jobs.jobs["main"].running
    proc.wait()
    # Session gone → done, no 10-minute wait; but only once it stays gone: one
    # refresh may miss a session record that is being rewritten.
    jobs.refresh(sessions_for(repo, ["main"]))
    assert jobs.jobs["main"].running
    jobs.refresh(sessions_for(repo, ["main"]))
    assert jobs.jobs["main"].status == "completed"

    # an external launch whose session never shows up closes after the grace period
    jobs.clear("main")
    jobs.record_external(spec, ["project-sandbox"])
    jobs.refresh({}, external_grace_s=-1)
    assert jobs.jobs["main"].status == "completed"


def test_short_external_run_finishes_on_its_own_summary(
    repo: Path, fake_cfg: Callable[..., Config]
) -> None:
    jobs = JobManager(repo, fake_cfg())
    job = jobs.record_external(LaunchSpec("topic", "bash"))
    summary = {"schema_version": 2, "outcome": "failure", "exit_code": 1, "failure_stage": "build"}
    path = Path(job.summary_path)
    path.write_text(json.dumps({"caller_id": job.run_id}))
    assert jobs.refresh({}) == [] and job.running
    path.write_text(json.dumps({**summary, "caller_id": "another-run"}))
    assert jobs.refresh({}) == [] and job.running
    path.write_text(json.dumps({**summary, "caller_id": job.run_id}))
    assert jobs.refresh({}) == [job]
    assert (job.status, job.failure_stage) == ("failed", "build")


def test_force_clear_drops_stuck_record(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    jobs = JobManager(repo, fake_cfg())
    jobs.record_external(LaunchSpec(branch="main", agent="claude"), ["x"])
    assert not jobs.clear("main")
    assert jobs.clear("main", force=True)
    assert "main" not in JobManager(repo, fake_cfg()).jobs


def test_running_guard_reads_other_instances(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    first = JobManager(repo, fake_cfg())
    second = JobManager(repo, fake_cfg())  # already open before the reservation
    spec = LaunchSpec(branch="main", agent="claude")
    job = first.record_external(spec, ["project-sandbox"])
    assert second.busy_reason("main", {})
    with pytest.raises(BusyError):
        second.start_background(bg("main", "sleep:30"), {})
    with pytest.raises(BusyError), second.interactive(spec, {}):
        pass
    with pytest.raises(BusyError):
        second.record_external(spec, ["project-sandbox"])
    assert second.jobs["main"].started_at == job.started_at


def test_simultaneous_reservations_are_serialized(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)
    managers = [JobManager(tmp_path, Config()) for _ in range(2)]

    def reserve(manager: JobManager) -> bool:
        barrier.wait(timeout=5)
        try:
            manager.record_external(LaunchSpec(branch="topic", agent="claude"), ["sandbox"])
        except BusyError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, managers)) == [False, True]


def test_refresh_syncs_records_and_notification_claims(tmp_path: Path) -> None:
    first = JobManager(tmp_path, Config())
    second = JobManager(tmp_path, Config())
    job = first.record_external(LaunchSpec(branch="topic", agent="claude"), ["sandbox"])
    second.refresh({})
    observed = second.jobs["topic"]
    job.status = "completed"
    job.notified = False
    first.save(job)
    assert second.refresh({}) == [observed]
    assert observed.status == "completed"  # reference held by a log view stays current
    assert first.mark_notified(job)
    assert not second.mark_notified(observed)
    assert second.refresh({}) == []
    first.clear("topic")
    second.refresh({})
    assert "topic" not in second.jobs


def test_run_paths_preserve_dotted_branches_and_are_unique(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, Config())
    paths = [jobs.new_run_paths(name) for name in ("release.v1", "release.v2", "release.v1")]
    assert len({p.log for p in paths}) == 3
    assert all("release.v" in p.log.name for p in paths)
    assert all(p.log.with_suffix(".md") == p.transcript() for p in paths)
    assert len({str(p) for run in paths for p in (run.log, run.summary, run.stdout)}) == 9


def test_summary_does_not_finish_a_live_adopted_process(tmp_path: Path) -> None:
    import json

    from project_sandbox_tui.jobs import JobRecord, _now

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        summary = tmp_path / "summary.json"
        summary.write_text(json.dumps({"exit_code": 0}))
        first = JobManager(tmp_path, Config())
        first.save(
            JobRecord("topic", bg("topic", "go"), proc.pid, _now(), summary_path=str(summary))
        )
        second = JobManager(tmp_path, Config())
        assert second.refresh({}) == []
        assert second.jobs["topic"].running
    finally:
        proc.terminate()
        proc.wait()
    assert second.refresh({})[0].status == "completed"


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "{}",
        '{"branch": "x", "spec": []}',
        '{"branch": "x", "spec": "bad"}',
        '{"branch": "x", "pid": true}',
        '{"branch": "x", "pid": 1e100}',
        '{"branch": "x", "pid": 1.5}',
        '{"branch": "x", "pid": -1}',
        '{"branch": "x", "pid": 2147483648}',
        '{"branch": "x", "spec": {"timeout": Infinity}}',
    ],
)
def test_malformed_records_are_ignored(tmp_path: Path, raw: str) -> None:
    jobs = JobManager(tmp_path, Config())
    jobs.jobs_dir.mkdir(parents=True)
    (jobs.jobs_dir / "broken.json").write_text(raw)
    jobs.load()
    assert jobs.jobs == {}


def test_failed_record_write_stops_detached_child(
    repo: Path, fake_cfg: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = JobManager(repo, fake_cfg())
    children = []
    real_popen = subprocess.Popen

    def spawn(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        children.append(proc)
        return proc

    def fail_save(job):
        for path in (job.log_path, job.summary_path, str(Path(job.log_path).with_suffix(".md"))):
            Path(path).write_text("unrecorded launch output")
        raise OSError("disk full")

    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(jobs, "save", fail_save)
    with pytest.raises(OSError, match="disk full"):
        jobs.start_background(bg("main", "sleep:30"), {})
    agents = [child for child in children if "--help" not in child.args]
    assert len(agents) == 1 and all(child.poll() is not None for child in children)
    assert not jobs.jobs and not jobs._procs
    assert not list(jobs.logs_dir.iterdir())


def test_failed_spawn_leaves_no_output_file(
    tmp_path: Path, fake_cfg: Callable[..., Config]
) -> None:
    cfg = fake_cfg()
    cfg.sandbox.command = str(tmp_path / "missing-sandbox")
    jobs = JobManager(tmp_path, cfg)
    with pytest.raises(FileNotFoundError):
        jobs.start_background(bg("main", "go"), {})
    assert not list(jobs.logs_dir.iterdir())
    assert not jobs.jobs and not jobs._procs


@pytest.mark.parametrize("forget", [False, True])
def test_replaced_child_is_reaped_without_refresh(
    tmp_path: Path, fake_cfg: Callable[..., Config], forget: bool
) -> None:
    jobs = JobManager(tmp_path, fake_cfg())
    job = jobs.start_background(bg("main", "sleep:0.3"), {})
    proc = jobs._procs["main"]
    if forget:
        jobs.clear("main", force=True)
    else:
        # Another manager finalised the record before this one next refreshed.
        job.status = "completed"
        JobManager(tmp_path, fake_cfg()).save(job)
    jobs.start_background(bg("main", "sleep:30"), {})
    # Replacing the branch's handle must neither terminate nor lose the old child.
    wait_for(lambda: proc.returncode is not None)
    assert proc.returncode == 0
    assert jobs._procs["main"].poll() is None


def test_parse_session_timestamps() -> None:
    from project_sandbox_tui.jobs import _parse_ts

    assert _parse_ts("2026-10-22T12:00:00.123456+00:00") == pytest.approx(1792670400.123456)
    assert _parse_ts("2026-10-22T14:00:00+02:00") == _parse_ts("2026-10-22T12:00:00Z")
    assert _parse_ts("invalid") == 0


def test_stop_uses_observed_runtime_and_handles_missing_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from project_sandbox_tui.jobs import JobRecord, _now
    from project_sandbox_tui.sandbox import SessionRecord

    jobs = JobManager(tmp_path, Config())
    job = JobRecord("topic", bg("topic", "go"), 12345, _now())
    jobs.save(job)
    session = SessionRecord(
        "sid", "sandbox-container", "", "", "claude", "running", 12345, _now(), "podman"
    )
    monkeypatch.setattr("project_sandbox_tui.jobs.os.killpg", lambda *args: None)
    monkeypatch.setattr("project_sandbox_tui.jobs.os.kill", lambda *args: None)
    monkeypatch.setattr("project_sandbox_tui.jobs.pid_alive", lambda pid: True)
    # Observe the actual runtime, then adopt without a session mapping at stop time.
    jobs.refresh({"topic": session})
    adopted = JobManager(tmp_path, Config())
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    spawn = Mock(side_effect=FileNotFoundError("podman missing"))
    monkeypatch.setattr(subprocess, "Popen", spawn)
    adopted.cancel("topic", {})
    adopted.cancel("topic", {})
    message = adopted.cancel("topic", {})
    assert "sent SIGKILL" in message and "container stop failed" in message
    assert spawn.call_args.args[0] == ["podman", "stop", "sandbox-container"]


@pytest.mark.parametrize("action", ["discard", "mark_notified", "interactive-exit"])
def test_stale_job_cannot_change_replacement_run(
    tmp_path: Path, fake_cfg: Callable[..., Config], monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    from contextlib import nullcontext

    first = JobManager(tmp_path, fake_cfg())
    second = JobManager(tmp_path, fake_cfg())
    spec = LaunchSpec("topic", "claude")
    monkeypatch.setattr("project_sandbox_tui.jobs._now", lambda: "2026-01-01T00:00:00Z")
    reservation = (
        first.interactive(spec, {})
        if action == "interactive-exit"
        else nullcontext(first.record_external(spec, ["old"]))
    )
    with reservation as old:
        assert second.clear("topic", force=True)
        monkeypatch.setattr("project_sandbox_tui.jobs._now", lambda: "2026-01-01T00:00:01Z")
        new = second.record_external(spec, ["new"])
        new.notified = False
        second.save(new)
        if action == "discard":
            first.discard(old)
        elif action == "mark_notified":
            assert not first.mark_notified(old)
        else:
            old.exit_code = 0
    assert JobManager(tmp_path, fake_cfg()).jobs["topic"] == new


@pytest.mark.parametrize("raw", [None, "{", "[]", '{"exit_code": "0"}', '{"exit_code": false}'])
def test_unusable_summary_does_not_report_success(tmp_path: Path, raw: str | None) -> None:
    jobs = JobManager(tmp_path, Config())
    summary = tmp_path / "summary.json"
    if raw is not None:
        summary.write_text(raw)
    jobs.save(JobRecord("topic", bg("topic", "go"), 0, "", summary_path=str(summary)))
    [finished] = jobs.refresh({})
    assert finished.status == "orphaned" and finished.exit_code is None


def test_summary_exit_code_takes_precedence_over_child_exit(
    tmp_path: Path, fake_cfg: Callable[..., Config]
) -> None:
    cfg = fake_cfg()
    cfg.sandbox.command = "true"
    jobs = JobManager(tmp_path, cfg)
    job = jobs.start_background(bg("topic", "go"), {})
    jobs._procs["topic"].wait(timeout=5)
    Path(job.summary_path).write_text(json.dumps({"exit_code": 75}))
    [finished] = jobs.refresh({})
    assert (finished.status, finished.exit_code) == ("rate_limited", 75)


def test_failed_record_replace_preserves_previous_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = JobManager(tmp_path, Config())
    old = jobs.record_external(LaunchSpec("topic", "claude"), ["old"])

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        jobs.save(JobRecord("topic", bg("topic", "new"), 0, "later"))
    assert JobManager(tmp_path, Config()).jobs["topic"] == old
    assert list(jobs.jobs_dir.glob("*.tmp")) == []


def test_boolean_exit_code_is_not_adopted_as_success() -> None:
    job = JobRecord.from_dict({"branch": "topic", "exit_code": False})
    assert job.exit_code is None


@pytest.mark.parametrize("same_pid", [False, True])
def test_cancel_escalation_belongs_to_one_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, same_pid: bool
) -> None:
    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))
    first = JobManager(tmp_path, Config())
    second = JobManager(tmp_path, Config())
    first.save(JobRecord("topic", bg("topic", "old"), 12345, "2026-01-01T00:00:00Z"))
    assert "SIGINT" in first.cancel("topic", {})
    pid = 12345 if same_pid else 12346
    second.save(JobRecord("topic", bg("topic", "new"), pid, "2026-01-01T00:01:00Z"))
    # A replacement run neither inherits the debounce nor skips its first signal.
    assert "SIGINT" in first.cancel("topic", {})
    assert signals == [(12345, signal.SIGINT), (pid, signal.SIGINT)]
    second.clear("topic", force=True)
    first.load()
    assert not first.cancel_started("topic")


def test_first_cancel_signals_only_the_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A wrapper such as `uv run` forwards SIGINT to the launcher; a group SIGINT
    # would arrive twice and abort the launcher's workspace capture.
    calls: list[tuple[str, int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: calls.append(("kill", pid, sig)))
    monkeypatch.setattr(os, "killpg", lambda pid, sig: calls.append(("killpg", pid, sig)))
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    jobs = JobManager(tmp_path, Config())
    jobs.save(JobRecord("topic", bg("topic", "go"), 12345, "2026-01-01T00:00:00Z"))
    for _ in range(3):
        jobs.cancel("topic", {})
    assert calls == [
        ("kill", 12345, signal.SIGINT),
        ("killpg", 12345, signal.SIGTERM),
        ("killpg", 12345, signal.SIGKILL),
    ]


def test_failed_final_save_keeps_the_return_code(
    repo: Path, fake_cfg: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = JobManager(repo, fake_cfg())
    job = jobs.start_background(bg("main", "exit:3"), {})
    jobs._procs["main"].wait()  # the child exited and was reaped; only Popen has its code
    Path(job.summary_path).unlink(missing_ok=True)  # no summary to fall back on

    def full_disk(_job: JobRecord) -> None:
        raise OSError("disk full")

    real_save = jobs.save
    monkeypatch.setattr(jobs, "save", full_disk)
    with pytest.raises(OSError):
        jobs.refresh({})
    monkeypatch.setattr(jobs, "save", real_save)
    [done] = jobs.refresh({})
    assert (done.status, done.exit_code) == ("failed", 3)


def test_load_swaps_in_a_complete_dict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker threads load while the UI thread iterates the jobs."""
    jobs = JobManager(tmp_path, Config(), tmp_path / "state")
    for branch in ("a", "b"):
        jobs.save(JobRecord(branch, LaunchSpec(branch=branch, agent="bash"), 0, "2026-01-01Z"))
    old = jobs.jobs
    during: list[bool] = []
    real = JobRecord.from_dict

    def spy(raw: dict) -> JobRecord:
        during.append(jobs.jobs is old)
        return real(raw)

    monkeypatch.setattr(JobRecord, "from_dict", spy)
    jobs.load()
    assert during == [True, True]
    assert jobs.jobs is not old and set(jobs.jobs) == {"a", "b"}


def test_external_session_survives_one_missed_refresh(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, Config(), tmp_path / "state")
    jobs.record_external(LaunchSpec(branch="topic", agent="claude"), ["sandbox"])
    session = SessionRecord("s1", "c1", str(tmp_path), "/ws/topic", "claude", "running", 1, "")
    jobs.refresh({"topic": session})
    jobs.refresh({})  # e.g. read while project-sandbox rewrote its record
    jobs.refresh({"topic": session})
    jobs.refresh({})
    assert jobs.jobs["topic"].running  # never two misses in a row
    replacement = SessionRecord("s2", "c2", str(tmp_path), "/ws/topic", "claude", "running", 1, "")
    jobs.refresh({"topic": replacement})  # a new shell launch reuses the workspace
    assert jobs.jobs["topic"].status == "completed"
    assert jobs.jobs["topic"].session_id == "s1"


def test_now_always_has_microseconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Records sort these strings: a missing fraction would sort after every other."""
    import project_sandbox_tui.jobs as jobs_module

    class Fixed:
        @staticmethod
        def now(tz: tzinfo | None = None) -> datetime:
            return datetime(2026, 1, 2, 3, 4, 5, 0, tzinfo=tz)

    monkeypatch.setattr(jobs_module, "datetime", Fixed)
    assert jobs_module._now() == "2026-01-02T03:04:05.000000Z"


def _no_feedback() -> Config:
    """Keep argv exact: the default command may resolve to a real project-sandbox
    (a runtime dependency) whose --mount support adds feedback mounts."""
    cfg = Config()
    cfg.feedback.enabled = False
    return cfg


def test_replaced_and_forgotten_records_move_to_history(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, _no_feedback())
    first = jobs.record_external(LaunchSpec("topic", "codex"), ["first"])
    first.status, first.session_id = "completed", "session-1"
    jobs.save(first)
    second = jobs.record_external(LaunchSpec("topic", "codex"), ["second"])
    second.status = "completed"
    jobs.save(second)
    assert [j.session_id for j in jobs.history("topic")] == ["session-1"]
    assert jobs.cancel("topic", {}).endswith("status cleared")  # x on a finished run
    fresh = JobManager(tmp_path, Config())
    assert "topic" not in fresh.jobs  # history is not adopted as current records
    assert [j.argv[0] for j in fresh.history("topic")] == ["second", "first"]
    assert fresh.history("other") == []


def test_history_keeps_newest_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import project_sandbox_tui.jobs as jobs_mod

    monkeypatch.setattr(jobs_mod, "HISTORY_PER_BRANCH", 2)
    jobs = JobManager(tmp_path, Config())
    for n in range(4):
        started = f"2026-01-0{n + 1}T00:00:00Z"
        jobs.save(JobRecord("topic", bg("topic", str(n)), 0, started, status="completed"))
        assert jobs.clear("topic")
    assert [j.spec.prompt_text for j in jobs.history("topic")] == ["3", "2"]


@pytest.mark.parametrize("operation", ["write_text", "replace"])
def test_failed_archive_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    jobs = JobManager(tmp_path, Config())
    jobs.save(JobRecord("topic", bg("topic", "go"), 0, "2026-01-01Z", status="completed"))
    history = jobs._history_dir("topic")
    original = getattr(Path, operation)

    def fail(path: Path, *args, **kwargs):
        if path.parent == history:
            if operation == "write_text":
                original(path, *args, **kwargs)  # a partial write also needs cleanup
            raise OSError("disk full")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, operation, fail)
    assert jobs.clear("topic")  # best-effort archiving must not prevent forgetting
    assert not list(history.iterdir())


def test_discarded_launch_stays_out_of_history(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, _no_feedback())
    first = jobs.record_external(LaunchSpec("topic", "codex"), ["first"])
    first.status = "completed"
    jobs.save(first)
    failed = jobs.record_external(LaunchSpec("topic", "codex"), ["failed"])
    jobs.discard(failed)  # the terminal launcher failed: the run never started
    assert "topic" not in jobs.jobs
    assert [j.argv[0] for j in jobs.history("topic")] == ["first"]


@pytest.mark.parametrize("code", [0, 7, 130])
def test_external_host_session_lifetime_and_adoption(tmp_path: Path, code: int) -> None:
    from project_sandbox_tui.launchers import host_command

    first = JobManager(tmp_path, Config())
    gate = tmp_path / "finish"
    argv = [
        sys.executable,
        "-c",
        "import pathlib, sys, time; "
        "gate = pathlib.Path(sys.argv[1]); "
        "exec('while not gate.exists(): time.sleep(0.01)'); "
        "sys.exit(int(sys.argv[2]))",
        str(gate),
        str(code),
    ]
    job = first.record_external(LaunchSpec("topic", "codex"), argv, host=True)
    second = JobManager(tmp_path, Config())
    assert second.busy_reason("topic", {})
    # No sandbox session, even after its usual external grace period.
    proc = subprocess.Popen(
        host_command(argv, job.summary_path), cwd=tmp_path, start_new_session=True
    )
    wait_for(lambda: Path(job.summary_path).exists())
    second.refresh({}, external_grace_s=-1)
    adopted = second.jobs["topic"]
    assert adopted.running and adopted.host and adopted.pid == proc.pid
    with pytest.raises(BusyError):
        second.start_background(bg("topic", "go"), {})
    with pytest.raises(BusyError):
        second.record_external(LaunchSpec("topic", "claude"), ["claude"], host=True)
    with pytest.raises(BusyError), second.interactive(LaunchSpec("topic", "claude"), {}):
        pass
    # Once observed, a live runner stays busy even if its summary is unavailable.
    Path(job.summary_path).unlink()
    assert second.refresh({}, external_grace_s=-1) == [] and adopted.running
    gate.touch()
    assert proc.wait(timeout=5) == code
    [finished] = second.refresh({})
    assert finished.exit_code == code and finished.status == status_for_exit(code)
    assert not second.busy_reason("topic", {})
    assert second.mark_notified(finished)
    assert first.refresh({}) == []
    assert second.clear("topic")
    assert second.history("topic")[0].host
    assert second.history("topic")[0].argv == argv


def test_external_host_runner_launch_failure_and_missing_runner(tmp_path: Path) -> None:
    from project_sandbox_tui.launchers import host_command

    jobs = JobManager(tmp_path, Config())
    job = jobs.record_external(LaunchSpec("topic", "codex"), [str(tmp_path / "missing")], host=True)
    proc = subprocess.Popen(
        host_command(job.argv, job.summary_path), cwd=tmp_path, start_new_session=True
    )
    assert proc.wait(timeout=5) == 127
    [finished] = jobs.refresh({})
    assert (finished.status, finished.exit_code) == ("failed", 127)
    jobs.mark_notified(finished)
    missing = jobs.record_external(LaunchSpec("topic", "codex"), ["codex"], host=True)
    assert jobs.refresh({}) == [] and missing.running
    [finished] = jobs.refresh({}, external_grace_s=-1)
    assert finished.status == "orphaned"


def test_external_host_runner_disappears_without_outcome(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, Config())
    job = jobs.record_external(LaunchSpec("topic", "codex"), ["codex"], host=True)
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=5)
    Path(job.summary_path).write_text(json.dumps({"pid": proc.pid}))
    [finished] = jobs.refresh({})
    assert finished.status == "orphaned" and finished.exit_code is None


def test_inline_host_reservation_uses_host_command_and_ignores_sandbox_metadata(
    tmp_path: Path,
) -> None:
    jobs = JobManager(tmp_path, Config())  # host sessions need no sandbox image
    spec = LaunchSpec("topic", "codex")
    with jobs.interactive(spec, {}, argv=["codex", "--host-option"], host=True) as job:
        assert job.host and job.argv == ["codex", "--host-option"]
        other = JobManager(tmp_path, Config())
        assert "host agent session" in (other.busy_reason("topic", {}) or "")
        rec = SessionRecord("sid", "container", "", "", "codex", "running", 1, "")
        other.refresh({"topic": rec})
        job.exit_code = 7
    done = JobManager(tmp_path, Config()).jobs["topic"]
    assert (done.status, done.exit_code) == ("failed", 7)
    assert not done.session_id and not done.container_name
    assert not jobs.busy_reason("topic", {})
    assert jobs.refresh({}) == []  # inline runs do not notify


def test_launch_reads_sessions_inside_jobs_lock(
    repo: Path, fake_cfg: Callable[..., Config]
) -> None:
    import fcntl

    jobs = JobManager(repo, fake_cfg())

    def sessions() -> dict[str, SessionRecord]:
        with (jobs.state_dir / "jobs.lock").open("a") as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return {"topic": SessionRecord("sid", "", "", "", "bash", "running", os.getpid(), "")}

    with pytest.raises(BusyError, match="sid"):
        jobs.start_background(bg("topic", "busy"), sessions)
    assert not jobs.jobs


def test_mount_support_comes_from_fresh_capability_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC
    from datetime import datetime as real_datetime

    from project_sandbox_tui import capabilities, feedback_transport

    probes: list[list[str]] = []

    def probe(command: list[str], *, cwd: Path | None = None) -> bool:
        probes.append(command)
        return False

    monkeypatch.setattr(feedback_transport, "supported", probe)
    jobs = JobManager(tmp_path, Config())
    command = ("project-sandbox",)
    assert jobs._mount_supported(command) is False  # no cache: probe once
    assert len(probes) == 1
    snapshot = capabilities.Capabilities(
        command=command,
        version="0.4.1",
        discovered_at=real_datetime.now(UTC),
        source="probe",
        help_ok=True,
        mount=True,
    )
    capabilities.save(snapshot, capabilities.cache_path(tmp_path))
    assert jobs._mount_supported(command) is True  # fresh cache: no --help
    assert len(probes) == 1


def _probed(cfg: Config, repo: Path, **fields: Any) -> None:
    """Cache a discovered snapshot for the fake launcher."""
    from datetime import UTC
    from datetime import datetime as real_datetime

    from project_sandbox_tui import capabilities

    snapshot = capabilities.Capabilities(
        command=tuple(cfg.sandbox_command()),
        version="0.4.1",
        discovered_at=real_datetime.now(UTC),
        source=fields.pop("source", "probe"),
        agents=fields.pop("agents", ("claude", "codex", "bash")),
        vcs_modes=fields.pop("vcs_modes", ("full", "read-only", "hidden")),
        runtimes=fields.pop(
            "runtimes",
            {name: capabilities.RuntimeStatus("usable") for name in ("auto", "docker")},
        ),
        runtime_source="doctor",
        **fields,
    )
    capabilities.save(snapshot, capabilities.cache_path(repo))


@pytest.mark.parametrize(
    ("spec_args", "agent", "message"),
    [
        ([], "copilot", "agent 'copilot' is not supported"),
        (["--vcs-access=none"], "claude", "--vcs-access=none is not supported"),
        (["--runtime", "podman"], "claude", "runtime 'podman' is not supported"),
    ],
)
def test_launch_refused_for_unsupported_settings(
    repo: Path, fake_cfg: Callable[..., Config], spec_args: list[str], agent: str, message: str
) -> None:
    from project_sandbox_tui.config import ConfigError

    cfg = fake_cfg()
    _probed(cfg, repo)
    jobs = JobManager(repo, cfg)
    spec = LaunchSpec("main", agent, mode="background", prompt_text="x", extra_args=spec_args)
    with pytest.raises(ConfigError, match=message):
        jobs.start_background(spec, {})
    assert "main" not in jobs.jobs  # nothing was started or recorded


def test_launch_allowed_when_supported_last_flag_wins(
    repo: Path, fake_cfg: Callable[..., Config]
) -> None:
    cfg = fake_cfg()
    cfg.sandbox.extra_args = ["--vcs-access=none"]  # overridden by the launch's own switch
    _probed(cfg, repo)
    jobs = JobManager(repo, cfg)
    spec = LaunchSpec(
        "main", "claude", mode="background", prompt_text="x", extra_args=["--vcs-access", "hidden"]
    )
    job = jobs.start_background(spec, {})
    assert job.status == "running"
    at = job.argv.index("--vcs-access", job.argv.index("--vcs-access=none"))
    assert job.argv[at + 1] == "hidden"


def test_fallback_snapshot_never_blocks(repo: Path, fake_cfg: Callable[..., Config]) -> None:
    cfg = fake_cfg()
    _probed(cfg, repo, source="fallback", agents=("claude",))
    jobs = JobManager(repo, cfg)
    job = jobs.start_background(
        LaunchSpec("main", "newagent", mode="background", prompt_text="x"), {}
    )
    assert job.spec.agent == "newagent"


@pytest.mark.parametrize(
    ("agent", "model", "message"),
    [
        ("claude", "opus", "supports only pi, opencode, bash"),
        ("opencode", "", "requires a model"),
    ],
)
def test_gateway_launch_refused_without_discovery(
    repo: Path, fake_cfg: Callable[..., Config], agent: str, model: str, message: str
) -> None:
    from project_sandbox_tui.config import ConfigError

    cfg = fake_cfg()
    cfg.network.agent_proxy = "http://127.0.0.1:4000/v1"
    jobs = JobManager(repo, cfg)
    spec = LaunchSpec("main", agent, model, mode="background", prompt_text="x", gateway=True)
    with pytest.raises(ConfigError, match=message):
        jobs.start_background(spec, {})
    assert "main" not in jobs.jobs


@pytest.mark.parametrize("error", [PermissionError, ProcessLookupError])
def test_failed_signals_allow_forgetting_background_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[OSError]
) -> None:
    jobs = JobManager(tmp_path, Config())
    jobs.save(JobRecord("topic", bg("topic", "hello"), 123, "2026-01-01T00:00:00Z"))

    def fail(pid: int, sig: int) -> None:
        assert pid == 123
        raise error

    monkeypatch.setattr(os, "killpg", fail)
    monkeypatch.setattr(os, "kill", fail)
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    for _ in range(2):
        assert "press x again" in jobs.cancel("topic", {})
    assert "forgotten" in jobs.cancel("topic", {})
    assert not JobManager(tmp_path, Config()).jobs


@pytest.mark.parametrize("mode", ["interactive", "external"])
def test_failed_reservation_removes_feedback_directory(
    repo: Path, fake_cfg: Callable[..., Config], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    jobs = JobManager(repo, fake_cfg())
    spec = LaunchSpec("@", "bash")

    def fail(job: JobRecord) -> None:
        assert Path(job.feedback_path).parents[1].is_dir()
        raise OSError("reservation failed")

    monkeypatch.setattr(jobs, "save", fail)
    with pytest.raises(OSError, match="reservation failed"):
        if mode == "interactive":
            with jobs.interactive(spec, {}):
                pytest.fail("unsaved job started")
        else:
            jobs.record_external(spec, ["example"])
    assert not list((jobs.state_dir / "runs").iterdir())


@pytest.mark.parametrize(
    ("schema", "outcome", "code", "status"),
    [
        (2, "failure", 124, "failed"),
        (2, "timeout", 124, "timeout"),
        (None, "failure", 124, "timeout"),
    ],
)
def test_exit_code_uses_session_outcome(
    tmp_path: Path, schema: int | None, outcome: str, code: int, status: str
) -> None:
    jobs = JobManager(tmp_path, Config())
    summary = tmp_path / "summary.json"
    job = JobRecord("topic", bg("topic", "go"), 0, "", summary_path=str(summary))
    summary.write_text(
        json.dumps(
            {
                "schema_version": schema,
                "outcome": outcome,
                "exit_code": code,
                "failure_stage": "build\x1b",
            }
        )
    )
    jobs.save(job)
    (finished,) = jobs.refresh({})
    assert finished.status == status and finished.exit_code == code
    assert finished.failure_stage == ("build" if schema else "")


def test_correlation_prefers_newest_caller_and_rejects_stale_summary(repo: Path) -> None:
    jobs = JobManager(repo, Config())
    summary = jobs.new_run_paths("topic").summary
    job = JobRecord(
        "topic",
        LaunchSpec("topic", "claude"),
        0,
        "2026-01-01T00:00:00Z",
        run_id="mine",
        external=True,
        summary_path=str(summary),
    )
    jobs.save(job)
    summary.parent.mkdir(parents=True)
    earlier = SessionRecord(
        "earlier",
        "",
        str(repo),
        "",
        "claude",
        "running",
        os.getpid(),
        "2026-01-01T00:00:00Z",
        caller_id="mine",
        phase="preparing",
        bookmark="topic",
    )
    latest = SessionRecord(
        "latest",
        "",
        str(repo),
        "",
        "claude",
        "running",
        os.getpid(),
        "2026-01-01T00:00:01Z",
        caller_id="mine",
        phase="preparing",
        bookmark="topic",
    )
    foreign = SessionRecord(
        "foreign",
        "",
        str(repo),
        "",
        "claude",
        "running",
        os.getpid(),
        "2026-01-01T00:00:02Z",
        caller_id="theirs",
        phase="preparing",
        bookmark="topic",
    )
    assert jobs.refresh({"topic": foreign}, records=[latest, earlier, foreign]) == []
    stored = jobs.jobs["topic"]
    assert (stored.session_id, stored.phase, stored.session_seen) == ("latest", "preparing", True)
    summary.write_text(
        json.dumps(
            {"schema_version": 2, "session_id": "earlier", "outcome": "failure", "exit_code": 1}
        )
    )
    jobs.refresh({"topic": foreign})
    jobs.refresh({"topic": foreign})
    assert (stored.status, stored.exit_code, stored.session_id) == ("completed", None, "latest")


def test_preparing_external_session_reserves_bookmark(repo: Path) -> None:
    rec = SessionRecord(
        "outside",
        "",
        str(repo),
        "",
        "claude",
        "running",
        os.getpid(),
        "",
        phase="preparing",
        bookmark="topic",
    )
    sessions = running_by_branch([rec], repo, ["topic"], None)
    assert "outside" in (JobManager(repo, Config()).busy_reason("topic", sessions) or "")


@pytest.mark.parametrize(
    ("result", "message"),
    [(0, "stop confirmed"), (3, "still stopping"), (1, "stop it from its terminal")],
)
def test_external_stop_through_launcher(
    tmp_path: Path,
    fake_cfg: Callable[..., Config],
    monkeypatch: pytest.MonkeyPatch,
    result: int,
    message: str,
) -> None:
    monkeypatch.setenv("SBX_FAKE_STOP_EXIT", str(result))
    jobs = JobManager(tmp_path, fake_cfg())
    job = JobRecord(
        "topic",
        LaunchSpec("topic", "claude"),
        0,
        "2026-01-01T00:00:00Z",
        external=True,
        session_id="abc",
    )
    jobs.save(job)
    assert message in jobs.cancel("topic", {})
    assert jobs.jobs["topic"].running
    assert jobs.jobs["topic"].stop_requested is (result in (0, 3))
    if result in (0, 3):
        jobs.refresh({}, external_grace_s=0)
        assert jobs.jobs["topic"].status == "interrupted"


@pytest.mark.parametrize("result", ["stopped", "stopping", "unresolved"])
def test_final_external_press_falls_back_to_runtime_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: str
) -> None:
    # An agent that ignores SIGTERM, such as an interactive bash, never finishes
    # a launcher stop; the third press stops its container through the runtime.
    from unittest.mock import Mock

    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    jobs = JobManager(tmp_path, Config())
    monkeypatch.setattr(jobs, "_stop_session", Mock(return_value=result))
    job = JobRecord(
        "topic",
        LaunchSpec("topic", "bash"),
        0,
        "2026-01-01T00:00:00Z",
        external=True,
        session_id="abc",
        container_name="sandbox-container",
        runtime="docker",
    )
    jobs.save(job)
    spawn = Mock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    jobs.cancel("topic", {})
    jobs.cancel("topic", {})
    spawn.assert_not_called()
    message = jobs.cancel("topic", {})
    assert "record forgotten" in message and "topic" not in jobs.jobs
    if result != "stopped":
        assert "requested container stop for sandbox-container" in message
        assert "stop it from its terminal" not in message
        assert spawn.call_args.args[0] == ["docker", "stop", "sandbox-container"]
    else:
        assert "session stop confirmed" in message
        spawn.assert_not_called()


@pytest.mark.parametrize(
    ("context", "argv", "expected"),
    [
        # The context the launcher recorded wins over the launch arguments.
        ("colima-work", ["project-sandbox", "--colima-profile=other"], "colima-work"),
        ("colima", [], "colima"),
        # Without a recorded context, the launched profile, then the launcher's default.
        ("", ["uv", "run", "--", "project-sandbox", "--colima-profile", "work"], "colima-work"),
        ("", ["project-sandbox", "--colima-profile=default"], "colima"),
        ("", ["project-sandbox", "--runtime=colima"], "colima-project-sandbox"),
    ],
)
def test_final_press_stops_a_colima_container_through_its_profile_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    context: str,
    argv: list[str],
    expected: str,
) -> None:
    from unittest.mock import Mock

    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    jobs = JobManager(tmp_path, Config())
    monkeypatch.setattr(jobs, "_stop_session", Mock(return_value="stopping"))
    jobs.save(
        JobRecord(
            "topic",
            LaunchSpec("topic", "bash"),
            0,
            "2026-01-01T00:00:00Z",
            argv=argv,
            external=True,
            session_id="abc",
            container_name="sandbox-container",
            runtime="colima",
            runtime_context=context,
        )
    )
    spawn = Mock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    for _ in range(3):
        message = jobs.cancel("topic", {})
    assert "requested container stop for sandbox-container" in message
    assert spawn.call_args.args[0] == [
        "docker",
        "--context",
        expected,
        "stop",
        "sandbox-container",
    ]


def test_session_record_context_reaches_the_colima_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from project_sandbox_tui.sandbox import SessionRecord

    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    jobs = JobManager(tmp_path, Config())
    monkeypatch.setattr(jobs, "_stop_session", Mock(return_value="unresolved"))
    jobs.save(JobRecord("topic", LaunchSpec("topic", "bash"), 0, "", external=True))
    rec = SessionRecord(
        "abc",
        "ctr",
        str(tmp_path),
        "",
        "bash",
        "running",
        None,
        "",
        runtime="colima",
        runtime_context="colima-work",
    )
    jobs.refresh({"topic": rec}, external_grace_s=0)
    reloaded = JobManager(tmp_path, Config())
    reloaded.load()
    assert reloaded.jobs["topic"].runtime_context == "colima-work"
    monkeypatch.setattr(reloaded, "_stop_session", Mock(return_value="unresolved"))
    spawn = Mock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    for _ in range(3):
        reloaded.cancel("topic", {"topic": rec})
    assert spawn.call_args.args[0] == ["docker", "--context", "colima-work", "stop", "ctr"]


@pytest.mark.parametrize("context", ["-H=tcp://evil", "desktop-linux", "colima-", "colima-a/b"])
def test_colima_fallback_refuses_a_foreign_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: str
) -> None:
    from unittest.mock import Mock

    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    jobs = JobManager(tmp_path, Config())
    monkeypatch.setattr(jobs, "_stop_session", Mock(return_value="unresolved"))
    jobs.save(
        JobRecord(
            "topic",
            LaunchSpec("topic", "bash"),
            0,
            "",
            external=True,
            session_id="abc",
            container_name="ctr",
            runtime="colima",
            runtime_context=context,
        )
    )
    spawn = Mock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    for _ in range(3):
        message = jobs.cancel("topic", {})
    spawn.assert_not_called()
    assert "check container ctr in colima" in message


@pytest.mark.parametrize("outcome", ["stopped", "stopping", "unresolved"])
def test_hard_cancel_requests_launcher_stop_before_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    from unittest.mock import Mock

    jobs = JobManager(tmp_path, Config())
    jobs.save(
        JobRecord(
            "topic",
            bg("topic", "go"),
            12345,
            "",
            session_id="abc",
            container_name="isolated",
            runtime="docker",
        )
    )
    signal_group = Mock()
    stop = Mock(return_value=outcome)
    runtime = Mock(side_effect=FileNotFoundError("fake runtime"))
    monkeypatch.setattr(JobManager, "STOP_DEBOUNCE_S", 0)
    monkeypatch.setattr(os, "killpg", signal_group)
    monkeypatch.setattr(os, "kill", Mock())
    monkeypatch.setattr(jobs, "_stop_session", stop)
    monkeypatch.setattr(subprocess, "Popen", runtime)
    assert "SIGINT" in jobs.cancel("topic", {})
    assert "SIGTERM" in jobs.cancel("topic", {})
    message = jobs.cancel("topic", {})
    assert "SIGKILL" in message
    assert signal_group.call_args.args == (12345, signal.SIGKILL)
    stop.assert_called_once_with("abc")
    if outcome == "stopped":
        runtime.assert_not_called()
    else:
        assert runtime.call_args.args[0] == ["docker", "stop", "isolated"]
        if outcome == "stopping":
            assert "session is still stopping" in message


@pytest.mark.parametrize("replace_run", [False, True])
@pytest.mark.parametrize("final_press", [False, True])
def test_pending_session_stop_leaves_jobs_lock_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace_run: bool, final_press: bool
) -> None:
    jobs = JobManager(tmp_path, Config())
    other = JobManager(tmp_path, jobs.cfg, jobs.state_dir)
    job = jobs.record_external(LaunchSpec("topic", "bash"), ["sandbox"])
    job.session_id = "old-session"
    jobs.save(job)
    if final_press:
        monkeypatch.setattr(jobs, "STOP_DEBOUNCE_S", 0)
        monkeypatch.setattr(jobs, "_stop_session", lambda _: "stopping")
        jobs.cancel("topic", {})
        jobs.cancel("topic", {})
    entered, release = Event(), Event()

    def stop_session(session_id: str) -> str:
        assert session_id == "old-session"
        entered.set()
        assert release.wait(10)
        return "stopping"

    monkeypatch.setattr(jobs, "_stop_session", stop_session)
    monkeypatch.setattr(jobs, "STOP_DEBOUNCE_S", 0 if final_press else 60)
    with ThreadPoolExecutor(max_workers=2) as pool:
        stopping = pool.submit(jobs.cancel_selected, job, {})
        try:
            assert entered.wait(5)
            repeated = pool.submit(other.cancel, "topic", {})
            assert "cancel already requested" in repeated.result(timeout=5)
            assert pool.submit(other.refresh, {}).result(timeout=5) == []
            current = other.jobs["topic"]
            if replace_run:
                assert pool.submit(other.clear, "topic", force=True).result(timeout=5)
                current = other.record_external(job.spec, ["replacement"])
            else:
                current.container_name = "discovered-during-stop"
                other.save(current)
        finally:
            release.set()
        message, forgotten = stopping.result(timeout=5)
    assert "session is still stopping" in message
    assert forgotten is (final_press and not replace_run)
    other.load()
    if forgotten:
        assert "topic" not in other.jobs
        assert other.history("topic")[0].container_name == "discovered-during-stop"
    else:
        assert other.jobs["topic"].run_id == current.run_id
        assert other.jobs["topic"].stop_requested is not replace_run
    if not replace_run and not final_press:
        assert other.jobs["topic"].container_name == "discovered-during-stop"
        assert "cancel already requested" in jobs.cancel("topic", {})


def test_unknown_session_id_and_timed_out_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    jobs = JobManager(tmp_path, Config())
    jobs.save(JobRecord("topic", LaunchSpec("topic", "claude"), 1, "", run_id="new"))
    assert "no session to stop yet" in jobs.cancel("topic", {})
    run = Mock(side_effect=subprocess.TimeoutExpired("project-sandbox", 15))
    monkeypatch.setattr(subprocess, "run", run)
    assert jobs._stop_session("sid") == "unresolved"
    assert run.call_args.args[0] == ["project-sandbox", "sessions", "stop", "sid"]
    assert run.call_args.kwargs["timeout"] == 15


def test_findings_are_bounded_and_round_trip(tmp_path: Path) -> None:
    jobs = JobManager(tmp_path, Config())
    summary = tmp_path / "summary.json"
    job = JobRecord("topic", bg("topic", "go"), 0, "", summary_path=str(summary))
    summary.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "exit_code": 0,
                "capture": {"status": "unknown"},
                "cleanup_errors": ["error"] * 12,
                "config_changes": [
                    {"tree": "workspace", "path": ".vscode/tasks.json\x1b", "kind": "modified"}
                ]
                * 500,
                "workspace_path": "X" * 350,
            }
        )
    )
    jobs.save(job)
    (finished,) = jobs.refresh({})
    findings = JobRecord.from_dict(finished.to_dict()).findings
    assert len(findings.config_changes) == 50 and findings.omitted_changes == 450
    assert len(findings.cleanup_errors) == 10 and findings.omitted_errors == 2
    assert len(findings.workspace_path) == 300
    first = findings.config_changes[0]
    assert (first.tree, first.path, first.kind) == ("workspace", ".vscode/tasks.json", "modified")
    assert "capture could not be verified" in findings.note
    assert findings == finished.findings


def test_cancel_releases_lock_during_stop_session_and_debounces_concurrent_presses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    jobs = JobManager(tmp_path, Config())
    job = JobRecord(
        "topic",
        LaunchSpec("topic", "claude"),
        0,
        "2026-01-01T00:00:00Z",
        external=True,
        session_id="abc",
    )
    jobs.save(job)
    other = JobManager(tmp_path, Config())
    entered, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def slow_stop(_self: JobManager, sid: str) -> str:
        calls.append(sid)
        entered.set()
        assert release.wait(5)
        return "stopping"

    monkeypatch.setattr(JobManager, "_stop_session", slow_stop)
    first_result: list[str] = []

    def run_first() -> None:
        first_result.append(jobs.cancel("topic", {}))

    t = threading.Thread(target=run_first)
    t.start()
    assert entered.wait(5)
    # Lock is NOT held across _stop_session: another instance can lock and load immediately.
    with other._locked():
        other.load()
    # A concurrent press on the same branch does not block or escalate past debounce.
    second = jobs.cancel("topic", {})
    assert "already requested" in second
    release.set()
    t.join(timeout=5)
    assert "still stopping" in first_result[0]
    assert calls == ["abc"]
    assert jobs.jobs["topic"].stop_requested is True
    # Pressing immediately after completion is also debounced within STOP_DEBOUNCE_S.
    assert "already requested" in jobs.cancel("topic", {})


def test_record_external_keeps_run_id_when_extra_args_set_a_caller_id(tmp_path: Path) -> None:
    cfg = Config()
    cfg.project.base_image = "img"
    cfg.sandbox.extra_args = ["--caller-id=shared"]
    jobs = JobManager(tmp_path, cfg)
    job = jobs.record_external(LaunchSpec("topic", "claude", extra_args=["--caller-id=profile"]))
    assert [a for a in job.argv if a.startswith("--caller-id=")][-1] == f"--caller-id={job.run_id}"
    assert f"--json-summary={job.summary_path}" in job.argv
