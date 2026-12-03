# session-findings Specification

## Purpose
Shows what project-sandbox reports at the end of a session that a user
should see before trusting or merging the result: changes to agent, editor and
repository configuration, and whether the work was captured onto the bookmark
and the session cleaned up. A run whose work was not captured never counts as
successful, so a workflow does not continue on a bookmark that lacks the work.

## Requirements

### Requirement: Findings are read from the summary
When a sandbox run finishes with a summary of `schema_version` 2 or newer,
sbx-tui SHALL store with the run its config changes, capture status,
finalization status, cleanup errors and workspace path. It SHALL keep at most
50 config changes and 10 cleanup errors, record how many were omitted, and
remove control characters from and truncate every text field. A summary
without these fields SHALL yield no findings.

#### Scenario: Agent edited editor settings
- **GIVEN** a run whose summary lists a `workspace` change to `.vscode/tasks.json`
- **WHEN** the run finishes
- **THEN** the run record holds one config change with that tree, path and kind

#### Scenario: Very many changes
- **GIVEN** a summary with 500 config changes
- **WHEN** the run finishes
- **THEN** the run record holds 50 of them and says that 450 were omitted

#### Scenario: Summary from an older launcher
- **GIVEN** a summary without `schema_version`
- **WHEN** the run finishes
- **THEN** the run has no findings

### Requirement: Findings are shown when a run finishes
The finished-run notification SHALL state the number of config changes and
SHALL state when work was not captured or cleanup failed, with warning
severity. The bookmark list SHALL mark a bookmark whose latest run has
findings, and the run detail and run history SHALL list them in full.

#### Scenario: Notification with config changes
- **GIVEN** a completed run with two config changes
- **WHEN** the TUI reports the finished run
- **THEN** the notification says that two config files changed and is shown as a warning

#### Scenario: Run without findings
- **GIVEN** a completed run whose summary has no config changes and capture status `captured`
- **WHEN** the TUI reports the finished run
- **THEN** the notification and the bookmark list are as before this change

#### Scenario: History
- **GIVEN** an archived run with findings
- **WHEN** the user opens the run history of its bookmark
- **THEN** the run's entry lists the findings

### Requirement: Review shows config changes
The review screen of a bookmark SHALL show the config changes of the
bookmark's latest run above the diff: each entry's tree, path and kind, and
for restored repository config its quarantine path and executable config keys.

#### Scenario: Restored Git config
- **GIVEN** the latest run has a `git` change with a quarantine path and `exec_keys` containing `core.hookspath`
- **WHEN** the user opens the review of that bookmark
- **THEN** the block above the diff names the config file, the quarantine path and `core.hookspath`

#### Scenario: No changes
- **GIVEN** the latest run has no config changes
- **WHEN** the user opens the review of that bookmark
- **THEN** no config change block is shown

### Requirement: Uncaptured work stops a workflow
A run on a bookmark whose capture status is `failed` SHALL NOT count as
successful. A workflow SHALL stop before its next step, and the message SHALL
say that the work was not captured and name the kept workspace. A capture
status of `unknown` SHALL be shown as a warning and SHALL NOT stop the
workflow.

#### Scenario: Capture failed in a workflow
- **GIVEN** a workflow step whose run exits 0 with capture status `failed`
- **WHEN** the run finishes
- **THEN** the next step does not start and the message names the workspace path

#### Scenario: Capture unknown
- **GIVEN** a workflow step whose run exits 0, reports success and has capture status `unknown`
- **WHEN** the run finishes
- **THEN** the next step starts and the notification warns that the capture could not be verified

#### Scenario: Working copy session
- **GIVEN** a run on the working copy with capture status `not_applicable`
- **WHEN** the run finishes
- **THEN** the run has no capture finding
