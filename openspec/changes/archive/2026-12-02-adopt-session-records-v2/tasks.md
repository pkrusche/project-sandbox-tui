# Tasks

## 1. Records and correlation

- [x] 1.1 Extend `SessionRecord` and `read_sessions` with `caller_id`, `phase`, `bookmark` and `outcome`, tolerating records without them; verify with `tests/test_sandbox.py` cases for a version 2 record, an unversioned record and a record with a null workspace path
- [x] 1.2 Add `Capabilities.caller_id` (probe, save, load, cache version bump) and `--caller-id=<run_id>` in `build_argv`; make the fake launcher accept the option and write version 2 records and summaries; verify with `tests/test_capabilities.py` and `tests/test_sandbox.py` cases for "Unsupervised run" and "Launcher without the option"
- [x] 1.3 Match records to runs by caller ID before workspace path in `JobManager._refresh` (newest `started_at` wins, foreign caller IDs excluded); verify with `tests/test_jobs.py` cases for "Session still preparing" and "Record of an earlier run on the same bookmark"
- [x] 1.4 Match records without a workspace path to bookmarks by project path and `bookmark` in `running_by_branch`, and use it in `busy_reason`; verify with `tests/test_sandbox.py` and a `tests/test_jobs.py` case for "Session started outside sbx-tui during image build"
- [x] 1.5 Show the record phase beside running runs in the bookmark list and run detail; verify with a `tests/test_app.py` Pilot case

## 2. Outcomes

- [x] 2.1 Add `status_for_summary` and `JobRecord.outcome` / `failure_stage` (serialized, sanitized, truncated), and use it at the three places `_refresh` maps a summary; verify with `tests/test_jobs.py` cases for "Command that exits 124", "Real timeout", "Summary from an older launcher" and the cancelled-run rule
- [x] 2.2 Ignore a summary whose `session_id` differs from the run's; verify with a `tests/test_jobs.py` case for "Stale summary file"
- [x] 2.3 Show the failure stage in the finished notification and run detail; verify with `tests/test_jobs.py` and `tests/test_app.py` cases for "Image build failed"

## 3. Stopping

- [x] 3.1 Add a `sessions stop` runner (argv from `cfg.sandbox_command()`, 15 s timeout, exit code mapped to stopped / stopping / unresolved) and a `sessions stop` subcommand in the fake launcher with a selectable exit code; verify with `tests/test_jobs.py`
- [x] 3.2 Use it in the SIGKILL stage of `_cancel` with the runtime CLI fallback; verify with `tests/test_jobs.py` cases for "Third press on Docker", "Session ID unknown" and "Podman session"
- [x] 3.3 Use it for interactive and external sandbox sessions, keeping the three-press forget and leaving host sessions unchanged; verify with `tests/test_jobs.py` cases for "External tmux session on Docker", "Interactive session on Apple container" and "Session ID not yet known"
- [x] 3.4 Run the stop from a worker in `app.py` and show the result message when it returns; verify with a `tests/test_app.py` Pilot case for "Stop in progress" that the interface stays responsive
- [x] 3.5 Send the first-stage SIGINT to the launcher process only and keep group signals for SIGTERM and SIGKILL, so a forwarding wrapper such as `uv run` does not deliver SIGINT twice; verify with `tests/test_jobs.py::test_first_cancel_signals_only_the_launcher` and `tests/test_container_smoke.py::test_real_stop_with_x`, which runs the launcher behind a SIGINT-forwarding wrapper
- [x] 3.6 On the third `x` for an interactive or external session whose stop is not confirmed, request `<runtime> stop <container>` before forgetting the record; verify with `tests/test_jobs.py::test_final_external_press_falls_back_to_runtime_stop` and the interactive bash case of `tests/test_container_smoke.py::test_real_stop_with_x`

## 4. Documentation and integration

- [x] 4.1 Update `docs/sessions.md` (cancelling, preparing state, outcomes), the `x` key description in `docs/usage.md` and `docs/architecture.md`, and add the CHANGELOG entry including the changed `x` behaviour
- [x] 4.2 With project-sandbox 0.5.0 on Docker or Colima, stop an unsupervised run and an external session with `x` and confirm the work is captured and the status is interrupted; record which runtimes report unresolved
  - 2026-12-02, scripted probe pressing `x` through `JobManager.cancel_selected`, Bash agent. The external session was registered with `record_external` and run in a pseudo-terminal whose shell ran `trap 'exit 143' TERM`, because an interactive bash ignores SIGTERM and never finishes a launcher stop.
  - Docker Desktop 29.10.1: one press stopped the unsupervised run (`interrupted`, exit 130) and the external session ("session stop confirmed", `interrupted`, exit 143). Both captured `work.txt`. Passed 3 of 3 with the launcher called directly and 3 of 3 through `uv run project-sandbox` after task 3.5. Before task 3.5, 2 of 5 unsupervised runs through `uv run` lost their capture to a second SIGINT.
  - Podman 6.0.1 (machine) and Apple Containers 1.7.1: one press stopped the unsupervised run with its work captured. For the external session the launcher reports unresolved on both runtimes ("session stop could not be confirmed; stop it from its terminal"). project-sandbox 0.5.0 confirms stops only for Docker and Colima.
  - Without the trap, the launcher's stop never ends an interactive bash: on Docker every press reports "session is still stopping". After task 3.6, `tests/test_container_smoke.py::test_real_stop_with_x` runs a real interactive bash and checks that the third press stops the container and the work is captured. It passes on Docker (launcher called directly and through `uv run`), Podman and Apple Containers. The launcher records the session as `interrupted` on Docker and as `failure` (exit 137) on Podman and Apple Containers, where it never received a stop request; upstream follow-up is in `~/workspace/project-sandboxer/TODO.md`.
  - 2026-12-03, Colima v0.10.3 (`project-sandbox` profile, Docker 29.5.2), project-sandbox 0.5.0, `test_real_stop_with_x` from the [Colima stop smoke test](../../../../docs/development.md#colima-stop-smoke-test):
    - Launcher Docker mode (`DOCKER_CONTEXT=colima-project-sandbox`, `--runtime docker`): passed 1 of 1. The first press captured the unsupervised run's work as `interrupted`; the first two presses on the external bash reported "session is still stopping"; the third stopped the container, and the launcher recorded `interrupted` with the work captured.
    - Native `--runtime colima`: before this change the fallback had no CLI for Colima, so the third press could only report "check container … in colima" (from the code; not run). With the profile-aware fallback (`docker --context <recorded runtime_context or colima-<profile>> stop`), passed 3 of 3 with the same outcomes as Docker mode. Colima confirms launcher stops like Docker, and no smoke containers or images were left behind.
