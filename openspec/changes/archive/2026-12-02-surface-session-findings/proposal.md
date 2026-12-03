# Proposal

## Why

project-sandbox 0.5.0 reports two things at the end of a session that a user
should see before trusting or merging the result, and sbx-tui shows neither:

- **Config changes.** The summary lists the agent's edits to watched agent and
  IDE configuration (`.claude/settings.json`, `.mcp.json`, `.codex`, `.pi`,
  `.opencode`, `.vscode/*`, `.idea/runConfigurations`, `.run`,
  `.devcontainer`) and repository config that the launcher restored. Such
  files can run commands on the host when opened.
- **Capture and cleanup results.** The launcher can finish a session without
  capturing the work onto the bookmark, for example when a read-only or hidden
  VCS session left a nested `.git` or `.jj`, or when repository config was
  changed during the session. It then keeps the workspace. sbx-tui reports
  such a run as completed, and a workflow continues on a bookmark that lacks
  the work.

## What Changes

- sbx-tui reads `config_changes`, `capture`, `finalization_status` and
  `cleanup_errors` from version 2 summaries and stores them with the run as
  *findings*.
- The finished-run notification, the run detail and the run history show the
  findings. The bookmark list marks a bookmark whose latest run has findings.
- The review screen shows the config changes of the bookmark's latest run
  above the diff, with each path, kind and any quarantine path.
- A run whose capture failed does not count as successful: workflows stop
  before the next step and the message names the kept workspace.
- Findings from the summary are treated as untrusted text: bounded in number
  and length and stripped of control characters.

## Capabilities

### New Capabilities

- `session-findings`: reading findings from the summary, where they are shown,
  and their effect on workflow continuation.

### Modified Capabilities

None.

## Impact

- `src/project_sandbox_tui/jobs.py`: `JobRecord.findings`, reading them in
  `_refresh`, `reported_success`.
- `src/project_sandbox_tui/app.py`, `widgets.py`: notification text and the
  bookmark marker.
- `src/project_sandbox_tui/screens/review.py`, `screens/history.py`,
  `screens/log.py`: display.
- `src/project_sandbox_tui/queue.py`: workflow continuation uses
  `reported_success`.
- `tests/fake_project_sandbox.py`: summaries with findings.
- Docs: `docs/sessions.md`, `docs/usage.md`, `docs/feedback.md`, the
  `sbx-tui-safety` skill, `CHANGELOG.md`.
- Depends on `support-project-sandbox-0-5` and on the summary reading added by
  `adopt-session-records-v2`.
