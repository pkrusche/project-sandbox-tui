# Tasks

## 1. Records and correlation

- [ ] 1.1 Extend `SessionRecord` and `read_sessions` with `caller_id`, `phase`, `bookmark` and `outcome`, tolerating records without them; verify with `tests/test_sandbox.py` cases for a version 2 record, an unversioned record and a record with a null workspace path
- [ ] 1.2 Add `Capabilities.caller_id` (probe, save, load, cache version bump) and `--caller-id=<run_id>` in `build_argv`; make the fake launcher accept the option and write version 2 records and summaries; verify with `tests/test_capabilities.py` and `tests/test_sandbox.py` cases for "Unsupervised run" and "Launcher without the option"
- [ ] 1.3 Match records to runs by caller ID before workspace path in `JobManager._refresh` (newest `started_at` wins, foreign caller IDs excluded); verify with `tests/test_jobs.py` cases for "Session still preparing" and "Record of an earlier run on the same bookmark"
- [ ] 1.4 Match records without a workspace path to bookmarks by project path and `bookmark` in `running_by_branch`, and use it in `busy_reason`; verify with `tests/test_sandbox.py` and a `tests/test_jobs.py` case for "Session started outside sbx-tui during image build"
- [ ] 1.5 Show the record phase beside running runs in the bookmark list and run detail; verify with a `tests/test_app.py` Pilot case

## 2. Outcomes

- [ ] 2.1 Add `status_for_summary` and `JobRecord.outcome` / `failure_stage` (serialized, sanitized, truncated), and use it at the three places `_refresh` maps a summary; verify with `tests/test_jobs.py` cases for "Command that exits 124", "Real timeout", "Summary from an older launcher" and the cancelled-run rule
- [ ] 2.2 Ignore a summary whose `session_id` differs from the run's; verify with a `tests/test_jobs.py` case for "Stale summary file"
- [ ] 2.3 Show the failure stage in the finished notification and run detail; verify with `tests/test_jobs.py` and `tests/test_app.py` cases for "Image build failed"

## 3. Stopping

- [ ] 3.1 Add a `sessions stop` runner (argv from `cfg.sandbox_command()`, 15 s timeout, exit code mapped to stopped / stopping / unresolved) and a `sessions stop` subcommand in the fake launcher with a selectable exit code; verify with `tests/test_jobs.py`
- [ ] 3.2 Use it in the SIGKILL stage of `_cancel` with the runtime CLI fallback; verify with `tests/test_jobs.py` cases for "Third press on Docker", "Session ID unknown" and "Podman session"
- [ ] 3.3 Use it for interactive and external sandbox sessions, keeping the three-press forget and leaving host sessions unchanged; verify with `tests/test_jobs.py` cases for "External tmux session on Docker", "Interactive session on Apple container" and "Session ID not yet known"
- [ ] 3.4 Run the stop from a worker in `app.py` and show the result message when it returns; verify with a `tests/test_app.py` Pilot case for "Stop in progress" that the interface stays responsive

## 4. Documentation and integration

- [ ] 4.1 Update `docs/sessions.md` (cancelling, preparing state, outcomes), the `x` key description in `docs/usage.md` and `docs/architecture.md`, and add the CHANGELOG entry including the changed `x` behaviour
- [ ] 4.2 With project-sandbox 0.5.0 on Docker or Colima, stop an unsupervised run and an external session with `x` and confirm the work is captured and the status is interrupted; record which runtimes report unresolved
