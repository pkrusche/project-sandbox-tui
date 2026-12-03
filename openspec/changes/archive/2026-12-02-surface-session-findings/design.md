# Design

## Context

- Every sandbox launch that sbx-tui starts writes a JSON summary
  (`--json-summary`), including interactive sessions.
- In 0.5.0 the summary has `config_changes`: a list of entries with `tree`
  (`workspace`, `git` or `jj`), a relative `path`, a `kind`, and for restored
  repository config optionally a `quarantine` path and `exec_keys`. It also
  has `capture.status` (`not_applicable`, `captured`, `failed`, `unknown`),
  `finalization_status`, `cleanup_errors` and `workspace_path`.
- `JobRecord.reported_success` (completed, exit 0 and a reported success)
  decides whether a workflow continues.
- sbx-tui has its own trust review for `.project-sandbox-tui.toml` and
  workflow files. Those files are not in the launcher's watched list, and an
  agent's edit to them already stays ineffective until reviewed.
- The summary is written by the launcher on the host, but paths in it come
  from the session checkout, which the agent controls.

## Goals / Non-Goals

**Goals:**
- A user sees config edits and missing captures where they decide what to do
  with a run: the notification, the bookmark list and the review screen.
- A workflow never continues on a bookmark whose work was not captured.

**Non-Goals:**
- Reverting or quarantining config changes from sbx-tui.
- Capturing a kept workspace from sbx-tui.
- Blocking merges or fast-forwards on findings.
- Watching sbx-tui's own config files through the launcher.

## Decisions

### D1 Findings are stored with the run record
`JobRecord.findings` holds the config changes (at most 50 entries, each text
field at most 300 characters, control characters removed, plus a count of
omitted entries), the capture status, the finalization status, up to 10
cleanup errors and the workspace path. They are archived with the run, so the
history screen shows them later.

### D2 Only a failed capture blocks a workflow
`reported_success` becomes false when the run targeted a bookmark and
`capture.status` is `failed`. `unknown` is shown as a warning and does not
block, because the launcher uses it when it cannot verify the tip, which also
happens for runs that changed nothing.
*Alternative:* block on `unknown` too. Not chosen: the integration check
(task 4.2) showed that project-sandbox 0.5.0 reports `failed` when it skips
capture for a nested repository and keeps the workspace for inspection, so the
`failed` rule already blocks that case.

### D3 Config changes inform, they do not block
The launcher reports changes in every VCS mode and restores repository config
itself. A change to `.vscode/settings.json` can be the task. sbx-tui shows the
list and leaves the decision to the reviewer; the review diff already contains
the workspace changes.

### D4 Where findings appear
- Finished notification: one added clause, for example "2 config changes" or
  "work not captured, workspace kept at PATH", and warning severity.
- Bookmark list: a marker on the run status until the record is cleared.
- Run detail and history: the full list.
- Review screen: a collapsible block above the diff, entries grouped by tree;
  `git` and `jj` entries show `exec_keys` and the quarantine path.

### D5 Legacy summaries
A summary without `schema_version`, or without these fields, yields no
findings and no warning.

## Risks / Trade-offs

- Notification noise for projects whose tasks edit editor settings → one
  clause, not one notification per file; no blocking.
- A long or hostile path in the summary → bounded and sanitized (D1), shown
  without markup.
- A blocked workflow needs manual capture → the message names the workspace,
  and `docs/sessions.md` describes capturing it by hand.

## Open Questions

- Should the bookmark marker clear when the user has opened the review screen,
  or only when the run record is cleared?
