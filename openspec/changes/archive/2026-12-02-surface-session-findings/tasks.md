# Tasks

## 1. Reading findings

- [x] 1.1 Add a `Findings` structure and `JobRecord.findings` (serialized, bounded, sanitized) and fill it wherever `_refresh` reads a summary; extend the fake launcher to write `config_changes`, `capture`, `finalization_status` and `cleanup_errors`; verify with `tests/test_jobs.py` cases for "Agent edited editor settings", "Very many changes" and "Summary from an older launcher"
- [x] 1.2 Make `reported_success` false for a bookmark run with capture status `failed`; verify with `tests/test_jobs.py` and `tests/test_workflow.py` cases for "Capture failed in a workflow", "Capture unknown" and "Working copy session"

## 2. Display

- [x] 2.1 Add the findings clause and warning severity to the finished notification and the external notify command text; verify with `tests/test_app.py` and `tests/test_notify.py` cases for "Notification with config changes" and "Run without findings"
- [x] 2.2 Mark bookmarks whose latest run has findings in the bookmark list; verify with a `tests/test_widgets.py` case
- [x] 2.3 List findings in the run detail and the run history screen; verify with a `tests/test_history.py` case for "History"
- [x] 2.4 Show the config change block above the diff in the review screen, without markup interpretation; verify with `tests/test_review.py` cases for "Restored Git config" and "No changes", including a path with markup characters

## 3. Workflow messages

- [x] 3.1 Report "work not captured" with the workspace path when a workflow stops for it, in the TUI and in the queue's blocked state; verify with `tests/test_queue.py` and `tests/test_workflow.py`

## 4. Documentation and integration

- [x] 4.1 Document findings, the review block and capturing a kept workspace by hand in `docs/sessions.md`, `docs/usage.md` and `docs/feedback.md`; add guidance on reviewing config changes to the `sbx-tui-safety` skill; add the CHANGELOG entry
- [x] 4.2 With project-sandbox 0.5.0, run a level 4 session that creates a nested `.git` and a full-access session that edits `.claude/settings.json`; record the summary's `capture.status` and `config_changes` for each and adjust design decision D2 if skipped capture reports `unknown`
  - 2026-12-02, Apple Containers 1.7.1, background Bash runs:
    - Level 4 (`--egress=sidecar --vcs-access=read-only`), nested `.git` created: `capture.status = "failed"` with all IDs null, `config_changes = []`. The launcher warned "Nested repository metadata appeared at …/nested/.git; leaving the workspace for manual inspection without automatic capture." Skipped capture reports `failed`, not `unknown`, so D2 stands unchanged.
    - Level 1 (`--no-firewall`), `.claude/settings.json` written: `capture.status = "captured"`, `config_changes = [{"kind": "added", "path": ".claude/settings.json", "tree": "workspace"}]`. This matches the earlier chroot result.
