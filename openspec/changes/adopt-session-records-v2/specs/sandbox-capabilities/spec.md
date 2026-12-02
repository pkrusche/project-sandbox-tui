# Spec Delta

## ADDED Requirements

### Requirement: The caller ID option is discovered
Capability discovery SHALL record from the launcher's `--help` whether
`--caller-id` exists and SHALL cache it with the snapshot. When discovery
failed, sbx-tui SHALL assume the option exists.

#### Scenario: Probe of a 0.5 launcher
- **GIVEN** the launcher's `--help` lists `--caller-id`
- **WHEN** discovery runs
- **THEN** the snapshot records that the caller ID option is supported
