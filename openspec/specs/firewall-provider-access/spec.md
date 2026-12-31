# firewall-provider-access Specification

## Purpose

Defines explicit model-provider and host-port access for sessions using the
launcher firewall, including how launch selections control that access.

## Requirements

### Requirement: Providers setting
`[defaults]`, each `[profiles.NAME]` and each action that sets its own `agent`
SHALL accept `providers`, a list whose entries are `anthropic` or `openai`. Any
other entry SHALL be a configuration error naming the key. An empty list SHALL
be valid. An action without its own `agent`, and an action in a workflow file,
SHALL NOT accept `providers`.

#### Scenario: Valid profile
- **GIVEN** `[profiles.local] agent = "pi"` and `providers = ["anthropic"]`
- **WHEN** sbx-tui loads the configuration
- **THEN** loading succeeds

#### Scenario: Unknown provider
- **GIVEN** `[profiles.local] providers = ["google"]`
- **WHEN** sbx-tui loads the configuration
- **THEN** loading fails naming `profiles.local.providers` and the allowed values

#### Scenario: Persona action
- **GIVEN** `[actions.check] persona = "checker"` and `providers = ["openai"]`
- **WHEN** sbx-tui loads the configuration
- **THEN** loading fails saying that `providers` needs the action's own `agent`

### Requirement: Persona selections derive providers
A launch selected through a persona and provider row SHALL use the providers
derived from the row: none for a gateway row and for a row whose agent is
Claude, Codex, Copilot or Antigravity. Other direct rows SHALL use their vendor
when it is Anthropic or OpenAI. sbx-tui SHALL NOT read a `providers` setting for persona selections.

#### Scenario: Claude Code row
- **WHEN** the user launches persona `implementer` with the Claude Code row at level 2
- **THEN** the launcher arguments contain no `--allow-anthropic`

#### Scenario: Gateway row
- **WHEN** the user launches persona `implementer` with the Gateway/OpenAI row at level 2
- **THEN** the launcher arguments contain `--agent-proxy` and no `--allow-openai`

### Requirement: Provider flags follow the egress mode
sbx-tui SHALL add `--allow-anthropic` and `--allow-openai` for the launch's
providers only when the launch does not use the agent gateway,
`network.internet_proxy` is empty, and the launch's egress is the launcher
firewall: levels 2 and 3, levels 4 to 6 with `security.egress = "firewall"`, or no
level with `network.no_firewall` false. In every other case it SHALL add
neither flag.

#### Scenario: Direct Pi profile at level 2
- **GIVEN** `[profiles.local] agent = "pi"` and `providers = ["anthropic"]`
- **WHEN** the user launches profile `local` at level 2
- **THEN** the launcher arguments contain `--egress=firewall` and `--allow-anthropic`, and no `--allow-openai`

#### Scenario: Firewall backend at level 5
- **GIVEN** `security.egress = "firewall"` and a profile with `providers = ["openai"]`
- **WHEN** the user launches that profile at level 5
- **THEN** the launcher arguments contain `--egress=firewall`, `--vcs-access=read-only` and `--allow-openai`

#### Scenario: Sidecar backend
- **GIVEN** `security.egress = "sidecar"` and a profile with `providers = ["anthropic"]`
- **WHEN** the user launches that profile at level 4
- **THEN** the launcher arguments contain `--egress=sidecar` and no `--allow-anthropic`

#### Scenario: Internet proxy
- **GIVEN** `network.internet_proxy` is set and a profile with `providers = ["anthropic"]`
- **WHEN** the user launches that profile at level 2
- **THEN** the launcher arguments contain no `--allow-anthropic`

#### Scenario: Gateway profile
- **GIVEN** a profile with `gateway = true` and `providers = ["anthropic"]`
- **WHEN** the user launches that profile at level 2
- **THEN** the launcher arguments contain no `--allow-anthropic`

#### Scenario: Level 1
- **GIVEN** a profile with `providers = ["anthropic"]`
- **WHEN** the user launches that profile at level 1
- **THEN** the launcher arguments contain `--no-firewall` and no `--allow-anthropic`

#### Scenario: Project without a level
- **GIVEN** no `security.level`, `network.no_firewall = false` and a profile with `providers = ["openai"]`
- **WHEN** the user launches that profile
- **THEN** the launcher arguments contain `--allow-openai`

### Requirement: Custom launches choose providers in the form
The custom launch form SHALL show a providers field when the agent is Pi,
OpenCode or Bash and the gateway is off, and SHALL hide it otherwise. The
choice SHALL be remembered with the other custom settings and SHALL follow the
same emission rules as a profile's `providers`.

#### Scenario: Custom Pi launch
- **GIVEN** the custom form has agent `pi`, gateway off and providers `anthropic`
- **WHEN** the user launches at level 2
- **THEN** the launcher arguments contain `--allow-anthropic`

#### Scenario: Custom Claude launch
- **WHEN** the user selects agent `claude` in the custom form
- **THEN** the providers field is not shown

### Requirement: Queued jobs keep their providers
A queued job SHALL store the providers resolved when it was queued and SHALL
run with them. A job saved without providers SHALL run with none.

#### Scenario: Job queued before the setting existed
- **GIVEN** a queued job record without a providers entry
- **WHEN** the job starts
- **THEN** the launcher arguments contain no `--allow-anthropic` or `--allow-openai`

### Requirement: Commit review uses the profile's providers
A commit summary run SHALL receive provider flags by the same rules as any
other launch of its profile or provider row, and SHALL NOT receive
`--allow-destination`.

#### Scenario: Direct OpenCode commit review with the firewall backend
- **GIVEN** `security.egress = "firewall"` and `commit_review.profile` names an OpenCode profile with `providers = ["openai"]`
- **WHEN** the user summarizes commits
- **THEN** the run's launcher arguments contain `--egress=firewall` and `--allow-openai`

### Requirement: Additional destinations
`network.allow_destinations` SHALL be a list of `HOST:PORT` entries with a port
from 1 to 65535 and IPv6 literals in brackets; a malformed entry SHALL be a
configuration error naming the entry. sbx-tui SHALL add
`--allow-destination` for each entry at levels 2 and 3 and for projects without a
level, and SHALL NOT add it at other levels or when `network.internet_proxy`
is set.

#### Scenario: Database port at level 2
- **GIVEN** `network.allow_destinations = ["db.example.org:5432"]`
- **WHEN** a launch runs at level 2
- **THEN** the launcher arguments contain `--allow-destination=db.example.org:5432`

#### Scenario: Not at level 4
- **GIVEN** `network.allow_destinations = ["db.example.org:5432"]`
- **WHEN** a launch runs at level 4
- **THEN** the launcher arguments contain no `--allow-destination`

#### Scenario: Missing port
- **GIVEN** `network.allow_destinations = ["db.example.org"]`
- **WHEN** sbx-tui loads the configuration
- **THEN** loading fails naming `network.allow_destinations` and the entry
