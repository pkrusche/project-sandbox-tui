# Proposal

## Why

sbx-tui infers what happened to a run from the launcher's exit code and finds a
run's session by comparing workspace paths. Both are guesses: any exit 124
counts as a timeout, a session that is still building its image has no
workspace path and is invisible, and stopping a stuck run ends with a raw
`docker stop` that the launcher knows nothing about. project-sandbox 0.5.0
publishes versioned session records and summaries with an explicit outcome and
phase, accepts a caller ID for correlation, and has `sessions stop` for a
verified graceful shutdown.

## What Changes

- sbx-tui passes `--caller-id=<run id>` on every sandbox launch and matches
  session records to runs by that ID first, by workspace path second.
- A session in the `preparing` phase is shown on its bookmark as preparing and
  reserves the bookmark, also for sessions started outside sbx-tui (matched by
  project path and bookmark).
- A finished run's status comes from the summary's `outcome` when the summary
  has `schema_version` 2 or newer. `failure_stage` is kept and shown, so a run
  that failed while preparing says so. Summaries without a schema version keep
  the exit-code mapping.
- A summary whose `session_id` differs from the run's known session is ignored.
- The last step of cancelling an unsupervised run uses
  `project-sandbox sessions stop SESSION_ID` and reports confirmed, in
  progress or unresolved. The raw runtime stop remains only as the fallback
  when the launcher cannot resolve the session.
- **BREAKING** `x` on an interactive or external-terminal session now asks the
  launcher to stop it gracefully instead of only explaining that the session
  must be stopped from its terminal. Forgetting the record still takes three
  presses.
- Capability discovery records whether the launcher has `--caller-id`.

## Capabilities

### New Capabilities

- `run-outcomes`: caller correlation, matching session records to runs and
  bookmarks, the preparing phase, and deriving a run's status from the
  summary.
- `session-stop`: how `x` stops unsupervised, interactive and external
  sessions through the launcher, and what each result means.

### Modified Capabilities

- `sandbox-capabilities`: discovery of `--caller-id`.

## Impact

- `src/project_sandbox_tui/sandbox.py`: `SessionRecord` fields (`caller_id`,
  `phase`, `bookmark`, `outcome`), `read_sessions`, `running_by_branch`,
  `--caller-id` in `build_argv`; `runtime_cli` stays for the fallback.
- `src/project_sandbox_tui/jobs.py`: `status_for_summary`, `JobRecord.outcome`
  and `failure_stage`, `_refresh`, `_cancel`, `record_external`.
- `src/project_sandbox_tui/app.py`, `widgets.py`: preparing state in the
  bookmark list, stop messages, running the stop command off the UI thread.
- `src/project_sandbox_tui/capabilities.py`: probe and cache field.
- `src/project_sandbox_tui/cleanup.py`: uses the same record reader; behaviour
  unchanged.
- `tests/fake_project_sandbox.py`: version 2 records and summaries, a
  `sessions stop` subcommand.
- Docs: `docs/sessions.md`, `docs/usage.md`, `docs/architecture.md`,
  `CHANGELOG.md`.
- Depends on `support-project-sandbox-0-5`.
