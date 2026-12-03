# run-outcomes Specification

## Purpose
Connects each sbx-tui run to the project-sandbox session that carries it out
and takes the run's result from the launcher's own record. A run is matched to
its session by caller ID, a session reserves its bookmark from the moment the
launcher accepts it, and the status and failure stage come from the summary
rather than from guesses based on the exit code.

## Requirements

### Requirement: Launches carry the run ID as caller ID
Every sandbox launch SHALL pass `--caller-id` with the run's ID when the
launcher supports the option.

#### Scenario: Unsupervised run
- **WHEN** the user starts an unsupervised run
- **THEN** the launcher arguments contain `--caller-id=` followed by the run ID stored in the run record

#### Scenario: Launcher without the option
- **GIVEN** the discovered launcher's `--help` has no `--caller-id`
- **WHEN** the user starts a launch
- **THEN** the launcher arguments contain no `--caller-id`

### Requirement: Session records are matched to runs by caller ID
sbx-tui SHALL match a session record to a run when the record's `caller_id`
equals the run ID, in any phase, and otherwise by workspace path. When several
records carry the same caller ID, the most recently started one SHALL be used.
A record whose caller ID names another run SHALL NOT be matched to this run by
path.

#### Scenario: Session still preparing
- **GIVEN** a run was started and its session record has `phase: preparing`, no workspace path and the run's caller ID
- **WHEN** the TUI refreshes
- **THEN** the run has the record's session ID and is shown as preparing

#### Scenario: Record of an earlier run on the same bookmark
- **GIVEN** an orphaned record of an earlier run with the same workspace path and another caller ID
- **WHEN** the TUI refreshes a new run on that bookmark
- **THEN** the new run does not take the earlier record's session ID or container name

### Requirement: Accepted sessions reserve their bookmark
A running session record SHALL reserve its bookmark from acceptance. A record
without a workspace path SHALL be matched to a bookmark when its project path
is the repository and its `bookmark` is the bookmark's name.

#### Scenario: Session started outside sbx-tui during image build
- **GIVEN** `project-sandbox --branch feature` was started in a shell and is still building its image
- **WHEN** the user tries to start a run on `feature` in the TUI
- **THEN** the TUI refuses because a session is preparing on that bookmark

### Requirement: Run status comes from the summary outcome
For a summary with `schema_version` 2 or newer and an outcome, sbx-tui SHALL
set the run status from the outcome: `success` completed, `failure` failed,
`timeout` timeout, `interrupted` interrupted, `rate_limited` rate limited.
For an `unknown` or missing outcome, or a summary without a schema version, it
SHALL use the exit-code mapping. A run that the user cancelled SHALL be
interrupted rather than failed.

#### Scenario: Command that exits 124
- **GIVEN** a Bash run whose command exits 124 and whose summary has outcome `failure`
- **WHEN** the run finishes
- **THEN** the run status is failed, not timeout

#### Scenario: Real timeout
- **GIVEN** a run that exceeded `--timeout` and whose summary has outcome `timeout`
- **WHEN** the run finishes
- **THEN** the run status is timeout

#### Scenario: Summary from an older launcher
- **GIVEN** a summary without `schema_version` and with `exit_code` 75
- **WHEN** the run finishes
- **THEN** the run status is rate limited

### Requirement: Failure stage is kept and shown
When the summary has a `failure_stage`, sbx-tui SHALL store it with the run and
show it in the run's detail and finished notification.

#### Scenario: Image build failed
- **GIVEN** a run whose summary has outcome `failure` and a failure stage
- **WHEN** the run finishes
- **THEN** the notification and the run detail name the failure stage

### Requirement: A summary of another session is ignored
When the run's session ID is known and the summary's `session_id` differs,
sbx-tui SHALL ignore the summary and use the process exit code.

#### Scenario: Stale summary file
- **GIVEN** a run with session ID A whose summary path holds a summary with session ID B
- **WHEN** the run finishes
- **THEN** the run status comes from the launcher's exit code
