# Spec Delta

## ADDED Requirements

### Requirement: The history flag is discovered
Capability discovery SHALL record from the launcher's `--help` whether
`--persist-agent-history` exists and SHALL cache it with the snapshot. When
discovery succeeded and the flag is missing, sbx-tui SHALL omit it from
launches and say so in the preview. When discovery failed, sbx-tui SHALL
assume the flag exists.

#### Scenario: Launcher without the flag
- **GIVEN** the discovered launcher's `--help` has no `--persist-agent-history` and `sandbox.persist_agent_history = true`
- **WHEN** the user starts a Claude launch
- **THEN** the launcher arguments contain no `--persist-agent-history` and the preview says the launcher does not support the setting
