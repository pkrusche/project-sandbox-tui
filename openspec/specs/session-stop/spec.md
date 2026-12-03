# session-stop Specification

## Purpose
Stops runs and sessions from sbx-tui through the launcher, so project-sandbox
can capture the work and close the session normally. Each press of `x` goes one
step further, and the result of a launcher stop is reported as confirmed, in
progress or unresolved. The runtime's own stop is used only when the launcher
cannot resolve the session.

## Requirements

### Requirement: Cancelling an unsupervised run ends with a launcher stop
Cancelling an unsupervised run SHALL keep the escalation of one step per
press: SIGINT, then SIGTERM, then SIGKILL. SIGINT SHALL be sent to the
launcher process only; SIGTERM and SIGKILL SHALL be sent to its process group.
After SIGKILL, when the session ID is known, sbx-tui SHALL run `sessions stop`
with that ID through `sandbox.command` and forget the run record.

#### Scenario: Launcher behind a forwarding wrapper
- **GIVEN** `sandbox.command = "uv run project-sandbox"` and a running unsupervised run
- **WHEN** the user presses `x` once
- **THEN** sbx-tui sends SIGINT to the `uv` process alone, the launcher receives it once, and the run's work is captured

#### Scenario: Third press on Docker
- **GIVEN** an unsupervised run on Docker that ignored SIGINT and SIGTERM
- **WHEN** the user presses `x` a third time
- **THEN** sbx-tui sends SIGKILL to the launcher, runs `sessions stop` with the session ID, and reports that the container stop is confirmed

#### Scenario: Session ID unknown
- **GIVEN** an unsupervised run without a known session ID and with a known container name
- **WHEN** the user presses `x` a third time
- **THEN** sbx-tui sends SIGKILL and requests the container stop from the runtime CLI as before

### Requirement: Stop results are reported
sbx-tui SHALL report the result of `sessions stop` by its exit code: 0 as
stopped, 3 as still stopping with the hint to press `x` again to check, and 1
as unresolved. The stop command SHALL NOT block the interface, and a command
that does not return within its timeout SHALL be reported as unresolved.

#### Scenario: Stop in progress
- **GIVEN** `sessions stop` exits 3
- **WHEN** the result arrives
- **THEN** the TUI says the session is still stopping and that `x` checks again

### Requirement: Unresolved stops fall back to the runtime
When `sessions stop` exits 1 or 2, cannot be run, or times out for an
unsupervised run that was killed, and the container name and runtime CLI are
known, sbx-tui SHALL request the container stop from the runtime CLI. When they
are not known, it SHALL name the container and runtime for the user to check.

#### Scenario: Podman session
- **GIVEN** a killed unsupervised run on Podman for which `sessions stop` exits 1
- **WHEN** the result arrives
- **THEN** sbx-tui runs `podman stop` for the run's container and says so

### Requirement: Interactive and external sessions can be stopped
For a running interactive or external-terminal sandbox session with a known
session ID, `x` SHALL run `sessions stop` with that ID and report the result.
The run record SHALL stay until the session ends or the third press forgets
it. An unresolved result SHALL say that the session must be stopped from its
terminal. Host sessions SHALL behave as before.

#### Scenario: External tmux session on Docker
- **GIVEN** a sandbox session running in a tmux window on Docker
- **WHEN** the user presses `x` on its bookmark
- **THEN** sbx-tui runs `sessions stop` with the session ID and reports the result, and the run ends as interrupted when the launcher exits

#### Scenario: Interactive session on Apple container
- **GIVEN** a running interactive session on Apple container for which `sessions stop` exits 1
- **WHEN** the user presses `x`
- **THEN** the TUI says the stop could not be confirmed and that the session is stopped from its terminal

#### Scenario: Session ID not yet known
- **GIVEN** an external session whose record has not appeared yet
- **WHEN** the user presses `x`
- **THEN** the TUI says there is no session to stop yet and the press counts towards forgetting the record

### Requirement: Unconfirmed interactive stops fall back to the runtime
When the third `x` on an interactive or external-terminal sandbox session finds
the stop not confirmed and the container name is known, sbx-tui SHALL request
`<runtime> stop <container>` before it forgets the record.

#### Scenario: Agent that ignores SIGTERM
- **GIVEN** an interactive bash session on Docker for which `sessions stop` keeps exiting 3
- **WHEN** the user presses `x` a third time
- **THEN** sbx-tui requests `docker stop` for the session's container and forgets the record, and the launcher captures the work as interrupted when the container exits
