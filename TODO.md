# OpenSpec follow-up for project-sandbox 0.5.0

All host checks are done and every 0.5.0 change is archived. The
[session records](openspec/changes/archive/2026-12-02-adopt-session-records-v2/tasks.md)
task 4.2 found that the first `x` sent SIGINT twice through `uv run`, which
could lose a run's work. Task 3.5 fixes this. It also found that `x` could not end an interactive `bash` session,
which ignores the launcher's SIGTERM. Task 3.6 stops the container through the
runtime on the third press. `test_real_stop_with_x` in the container smoke
test covers both. The launcher-side fix is noted in
`~/workspace/project-sandboxer/TODO.md`.

Docker Desktop, Podman and Apple Containers run on this host, but the Claude
Code sandbox blocks their sockets: run runtime checks outside it. The egress
sidecar on Apple Containers holds host port 3129, so level 3 to 5 runs on Docker
fail to start their own sidecar while it runs. For Podman tests on macOS, set
`CONTAINER_HOST` to the machine socket and pass a short `--basetemp`: the
tests isolate `XDG_RUNTIME_DIR`. Run smoke tests one at a time, not with `&`
from a script: a non-interactive shell starts background commands with SIGINT
ignored, the launcher inherits that, and `x` then cannot stop a run.

## Evidence from the locked 0.5.0 launcher

- 2026-12-02, Docker Desktop 29.10.1: the container smoke test's lifecycle run
  (background feedback, both skill copies, read-only context) and commit
  summary mount test passed. The level 3 gateway test passed on Apple
  Containers 1.7.1.
- 2026-12-02, Apple Containers 1.7.1: a level 4 run that created a nested
  `.git` reported capture `failed` and left the workspace for inspection. A
  level 1 run reported capture `captured` and a `workspace` config change of
  kind `added` for `.claude/settings.json`.
- A level 2 Pi dry run reported no provider hosts with an empty
  `providers` list. With `providers = ["anthropic"]` the warning cleared.
- The [upstream 0.5.0 release](https://github.com/pkrusche/project-sandbox/releases/tag/v0.5.0)
  is tagged and matches the locked version.

## Implementation decisions

- The Custom launch form offers a provider choice for direct Pi, OpenCode and
  Bash. Profiles use explicit providers, and personas derive them from the
  catalogue row.
- If the launcher cannot confirm an interactive stop, the TUI directs the user
  to the session's terminal. On the third press, and after a hard kill of an
  unsupervised run, the TUI asks the runtime to stop the container.
- The first `x` sends SIGINT to the launcher process only. SIGTERM and SIGKILL
  go to its process group.
- The bookmark findings marker lasts until the current run record is cleared
  or replaced. Archived findings remain visible in the operation history.
- Claude history stays temporary by default. The capability cache version
  was bumped once for the launcher 0.5 settings.

[Project-sandbox 0.5 support](openspec/changes/archive/2026-12-02-support-project-sandbox-0-5),
[session records](openspec/changes/archive/2026-12-02-adopt-session-records-v2),
[session findings](openspec/changes/archive/2026-12-02-surface-session-findings),
[shareable workflows](openspec/changes/archive/2026-12-02-make-workflows-shareable),
[firewall provider access](openspec/changes/archive/2026-12-02-add-firewall-provider-access)
and [Claude history](openspec/changes/archive/2026-12-02-add-agent-history-persistence)
are archived with their main specs synced.
