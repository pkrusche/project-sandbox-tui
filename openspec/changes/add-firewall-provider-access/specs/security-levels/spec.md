# Spec Delta

## MODIFIED Requirements

### Requirement: Levels compile to launcher flags
A launch with a security level SHALL emit exactly these network and VCS flags:
level 1 `--no-firewall`; level 2 `--egress=firewall` plus level-2 sources and
destinations; level 3 the egress backend flag; level 4 the level 3 flag plus
`--vcs-access=read-only`; level 5 the level 3 flag plus `--vcs-access=hidden`.
At levels 2 to 5 it SHALL additionally emit the launch's provider flags
(`--allow-anthropic`, `--allow-openai`) when the firewall-provider-access rules
apply, and no other network or VCS flag.

#### Scenario: Level 4 with the sidecar backend
- **GIVEN** the egress backend is sidecar
- **WHEN** a launch runs at level 4
- **THEN** the launcher arguments contain `--egress=sidecar` and `--vcs-access=read-only`, and no `--no-firewall`, `--extra-domain`, `--allow-github`, `--allow-anthropic`, `--allow-openai` or `--allow-destination`

#### Scenario: Level 1
- **WHEN** a launch runs at level 1
- **THEN** the launcher arguments contain `--no-firewall` and no `--egress` or `--vcs-access`

#### Scenario: Level 3 with the firewall backend and a provider
- **GIVEN** the egress backend is firewall and the launch's providers are `anthropic`
- **WHEN** a launch runs at level 3
- **THEN** the network flags are exactly `--egress=firewall` and `--allow-anthropic`

### Requirement: Previews show the effective isolation
The launch form preview, the workflow picker and dry-run previews SHALL show
each job's level, its egress backend and the network and VCS flags it compiles
to, including provider and destination flags. A Copilot provider SHALL be
shown as also allowing GitHub hosts. A Pi or OpenCode launch that runs behind
the launcher firewall without the gateway and without providers SHALL be shown
as reaching no model provider.

#### Scenario: Copilot at level 3
- **WHEN** the user selects a Copilot provider at level 3
- **THEN** the level hint says that Copilot also allows GitHub hosts

#### Scenario: Direct Pi launch without providers
- **GIVEN** a Pi profile without the gateway and without `providers`
- **WHEN** the user previews a launch of that profile at level 2
- **THEN** the level hint says that no model provider is reachable and names the `providers` setting
