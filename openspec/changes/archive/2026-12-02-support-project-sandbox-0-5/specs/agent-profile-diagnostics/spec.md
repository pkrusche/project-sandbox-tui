# Spec Delta

## ADDED Requirements

### Requirement: Doctor checks the launcher version
Doctor SHALL report a failure when the launcher that `sandbox.command` runs is
older than project-sandbox 0.5.0, naming the found version, the required
version and how to upgrade. When the version cannot be read, doctor SHALL
report a warning and SHALL NOT report a version failure.

#### Scenario: Launcher from the 0.4 line
- **GIVEN** `sandbox.command --version` prints `project-sandbox 0.4.2`
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor reports a failure saying 0.4.2 is too old and sbx-tui needs 0.5.0 or newer

#### Scenario: Current launcher
- **GIVEN** `sandbox.command --version` prints `project-sandbox 0.5.0`
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** the launcher version check passes
