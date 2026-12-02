# Spec Delta

## MODIFIED Requirements

### Requirement: Levels own network and VCS flags
When a launch has a security level, sbx-tui SHALL refuse it before running the
launcher if the effective shared, profile or custom extra arguments contain
`--no-firewall`, `--egress`, `--extra-domain`, `--allow-github`,
`--allow-anthropic`, `--allow-openai`, `--allow-destination`, `--vcs-access`,
`--pi-ollama`, or a proxy or CA flag. The error SHALL name the setting.

#### Scenario: Profile argument conflicts with the level
- **GIVEN** `security.level = 3` and `[profiles.web] extra_args = ["--extra-domain=example.org"]`
- **WHEN** the user launches profile `web`
- **THEN** sbx-tui refuses the launch naming `profiles.web.extra_args` and suggests `network.extra_domains` with level 2

#### Scenario: Provider flag in profile arguments
- **GIVEN** `security.level = 3` and `[profiles.pi] extra_args = ["--allow-anthropic"]`
- **WHEN** the user launches profile `pi`
- **THEN** sbx-tui refuses the launch naming `profiles.pi.extra_args` and `--allow-anthropic`

#### Scenario: Destination flag in shared arguments
- **GIVEN** `security.level = 2` and `sandbox.extra_args = ["--allow-destination=db.example.org:5432"]`
- **WHEN** the user starts any launch
- **THEN** sbx-tui refuses the launch naming `sandbox.extra_args` and `--allow-destination`

#### Scenario: Unrelated argument is kept
- **GIVEN** `security.level = 3` and profile extra arguments `--memory=16g`
- **WHEN** the user launches that profile
- **THEN** the launcher arguments contain `--memory=16g`
