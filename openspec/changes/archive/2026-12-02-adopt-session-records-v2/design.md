# Design

## Context

- `sandbox.read_sessions` reads the launcher's record files directly on every
  refresh tick (no subprocess) and downgrades `running` to `orphaned` when the
  PID is gone. `running_by_branch` maps records to bookmarks by resolved
  workspace path.
- `jobs.JobManager._refresh` decides a finished run's status with
  `status_for_exit` (0, 124, 75, 130) from the summary's `exit_code` or the
  process return code. External-terminal runs are considered finished after
  their session record disappears, with a grace period that covers the image
  build because 0.4 wrote the record only once the container started.
- `JobManager._cancel` escalates one step per `x`: SIGINT, SIGTERM, then
  SIGKILL plus `<runtime> stop <container>`. Interactive and external sessions
  cannot be signalled; `x` only explains this and forgets the record on the
  third press.
- Every launch already has a unique run ID (`JobRecord.run_id`) and its own
  summary path.
- In 0.5.0, records exist from acceptance (`phase: preparing`,
  `workspace_path` null until known, `bookmark` set for branch sessions),
  carry `caller_id`, and are replaced atomically. Summaries carry `outcome`
  (`success`, `failure`, `timeout`, `interrupted`, `rate_limited`, `unknown`),
  `failure_stage` and separate exit codes. `sessions stop ID` exits 0 when
  termination is confirmed, 3 when it is in progress, 1 when unresolved and 2
  for invalid arguments. It can stop running containers on Docker Engine,
  Docker Desktop and Colima; on Apple container, Podman and chroot it only
  cancels during preparation.

## Goals / Non-Goals

**Goals:**
- A run's status says what the launcher recorded, not what an exit code
  suggests.
- A bookmark is reserved from the moment the launcher accepts a session.
- Stopping goes through the launcher wherever the launcher can confirm it.

**Non-Goals:**
- Replacing the direct record read with `sessions list --json`: a subprocess
  per refresh tick is too slow.
- Verifying launcher identity against PID reuse. The record's identity tokens
  are opaque; sbx-tui keeps its PID check, which errs towards "still running".
- Stopping sessions that sbx-tui has no run record for.
- Showing capture and cleanup results (see `surface-session-findings`).

## Decisions

### D1 The run ID is the caller ID
`build_argv` adds `--caller-id=<run_id>` when the launcher has the flag. The
run ID is a UUID hex string, within the launcher's limit of 256 bytes without
control characters.
*Alternative:* correlate by the record's `artifacts.summary` path. Rejected: it
exists only for launches with a file summary and needs path normalisation,
while the caller ID is exact.

### D2 Matching order
For a run: a record whose `caller_id` equals the run ID, in any phase; else
the existing workspace-path match. For a bookmark without a run: workspace
path; else, when the record has no workspace path yet, `project_path` equal to
the repository and `bookmark` equal to the bookmark name. A record with a
caller ID that belongs to another run of the same bookmark is not matched by
path to this run.

### D3 Preparing is a display state, not a new run status
`JobRecord.status` stays `running`. The record's `phase` is shown next to it
(`preparing`, `stopping`, `finalizing`). With records present from acceptance,
an external run counts as seen as soon as its record matches by caller ID; the
grace period remains for launchers without the flag.

### D4 `status_for_summary` replaces exit-code inference when it can
With `schema_version >= 2` and a non-null `outcome`: `success` → completed,
`failure` → failed, `timeout` → timeout, `interrupted` → interrupted,
`rate_limited` → rate_limited. `unknown`, a null outcome or a summary without
a schema version fall back to `status_for_exit` on the effective `exit_code`.
The existing rule that a run the user cancelled is `interrupted` rather than
`failed` stays. Unknown fields are ignored and all text is sanitized and
truncated before display.

### D5 Stop through the launcher, keep the signal stages
Unsupervised runs are children of sbx-tui, and the launcher documents direct
SIGINT and SIGTERM as supported, so the first two stages are kept. SIGINT now
goes to the launcher process alone: `uv run` (0.11) forwards SIGINT to its
child, so a group SIGINT reached the launcher twice and the second one aborted
its workspace capture (found in task 4.2). SIGTERM and SIGKILL still go to the
process group, so a wrapper that does not forward SIGINT is stopped by the
second press. The
third stage sends SIGKILL to the launcher, then runs
`sessions stop SESSION_ID`. Exit 0 and 3 are reported as such. Exit 1 falls
back to `<runtime> stop <container>` when the container and runtime CLI are
known, which keeps today's behaviour on Apple container and Podman. Exit 2 or
a launcher without the subcommand is treated like exit 1.
For interactive and external sessions the first `x` runs `sessions stop`;
later presses repeat it to check progress, and the third still forgets the
record. If the stop is still not confirmed on the third press, sbx-tui also
runs `<runtime> stop <container>`: project-sandbox 0.5.0 stops a Docker
session with one SIGTERM to the container's init, which an interactive `bash`
ignores, and reports other runtimes as unresolved (found in task 4.2). The launcher handles the request as an interrupted session, so work is
captured by its normal rules.
*Alternative:* use `sessions stop` for every stage. Rejected for owned runs:
signals work on every runtime, while `sessions stop` cannot stop a running
Apple container or Podman session.

### D6 The stop command runs off the UI thread
`sessions stop` waits briefly for evidence. It runs in a worker with a timeout
(15 s); the message appears when it returns, and the debounce applies as
today.

### D7 Discovery
`Capabilities.caller_id` comes from `--help`. `sessions stop` is not probed:
sbx-tui tries it and treats exit 2 as unsupported.

## Risks / Trade-offs

- A record that is replaced while sbx-tui reads it → the launcher replaces
  records atomically; a read error still skips the record for one tick, as
  today.
- `x` now acts on interactive sessions, which may surprise users who pressed
  it to read the hint → the message says what was requested, and the
  launcher's stop is graceful with capture.
- Two records with the same caller ID (the launcher allows duplicates) → the
  newest `started_at` wins.

## Extra Questions

- An unresolved stop of an interactive session on Apple container or
  Podman should offer the raw runtime stop as a further step.
