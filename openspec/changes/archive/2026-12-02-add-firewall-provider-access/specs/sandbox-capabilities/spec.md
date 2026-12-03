# Spec Delta

## ADDED Requirements

### Requirement: Provider and destination flags are discovered
Capability discovery SHALL record from the launcher's `--help` whether
`--allow-anthropic` and `--allow-openai` exist and whether
`--allow-destination` exists, and SHALL cache both facts with the snapshot.
When discovery succeeded and a flag is missing, sbx-tui SHALL omit that flag
from launches and say so in the preview. When discovery failed, sbx-tui SHALL
assume the flags exist.

#### Scenario: Launcher without provider flags
- **GIVEN** the discovered launcher's `--help` has no `--allow-anthropic`
- **WHEN** the user launches a profile with `providers = ["anthropic"]` at level 2
- **THEN** the launcher arguments contain no `--allow-anthropic` and the preview says the launcher does not support provider flags

#### Scenario: Cache from an earlier sbx-tui
- **GIVEN** a cached snapshot written before this change
- **WHEN** sbx-tui loads it
- **THEN** the snapshot is ignored and discovery runs again
