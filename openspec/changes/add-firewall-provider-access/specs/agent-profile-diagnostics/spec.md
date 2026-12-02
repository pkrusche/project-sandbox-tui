# Spec Delta

## ADDED Requirements

### Requirement: Selections without providers are reported
Doctor SHALL warn about a `defaults`, profile or own-agent action selection
that runs Pi or OpenCode without the gateway, without a `providers` key and
without `--pi-ollama`, unless `network.internet_proxy` is set. The warning
SHALL name the config key to add and say that an empty list keeps the session
without a provider.

#### Scenario: Direct Pi profile to migrate
- **GIVEN** `[profiles.local] agent = "pi"` without `gateway` and without `providers`
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor warns naming `profiles.local.providers` with an example value

#### Scenario: Deliberately no provider
- **GIVEN** `[profiles.local] agent = "pi"` and `providers = []`
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor reports no providers warning for `profiles.local`

#### Scenario: Gateway profile
- **GIVEN** `[profiles.gw] agent = "opencode"`, `gateway = true` and a model
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor reports no providers warning for `profiles.gw`

#### Scenario: Bash profile
- **GIVEN** `[profiles.shell] agent = "bash"` without `providers`
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor reports no providers warning for `profiles.shell`
