# Proposal

## Why

Since project-sandbox 0.5.0 the firewall admits only the provider a session
needs. Claude, Codex and Copilot get their own provider from the launcher; Pi,
OpenCode and Bash reach none unless the launch passes `--allow-anthropic` or
`--allow-openai`. sbx-tui security levels own these flags, so a Pi or OpenCode
profile that uses host credentials (not the agent gateway) can no longer reach
its model at level 2, at levels 3 to 5 with `security.egress = "firewall"`, or
without a level. Extra domains are also limited to TCP 443, and another port
needs the new `--allow-destination HOST:PORT`.

## What Changes

- New `providers` setting (a list of `anthropic` and `openai`) on `[defaults]`,
  `[profiles.NAME]` and actions that set their own `agent`. It names the model
  providers the launch may reach directly. An empty list means none, on purpose.
- Persona selections derive the providers from the provider row: a row whose
  agent has no provider of its own and does not use the gateway gets its
  vendor's provider. Rows for Claude Code, Codex, Copilot and the gateway need
  none, so today's built-in rows add no flag.
- Custom launches get a providers field in the launch form when the agent is
  Pi, OpenCode or Bash without the gateway.
- sbx-tui emits `--allow-anthropic` / `--allow-openai` only for launches whose
  egress is the launcher firewall without an Internet proxy. Sidecar launches,
  proxy launches, gateway launches and `--no-firewall` launches get none,
  because the launcher rejects or does not need them there.
- `sbx-tui doctor` warns about each Pi or OpenCode selection without the
  gateway and without a `providers` key, with the line to add.
- Launch previews show the provider flags, or say that no model provider is
  reachable.
- New `network.allow_destinations` (a list of `HOST:PORT`) adds
  `--allow-destination` at level 2 and for projects without a level.
- Capability discovery records whether the launcher has the provider and
  destination flags; they are left out for a launcher without them.

## Capabilities

### New Capabilities

- `firewall-provider-access`: the `providers` setting, derivation for persona
  selections, the custom-launch field, when provider flags are emitted, and
  `network.allow_destinations`.

### Modified Capabilities

- `security-levels`: levels compile to the provider flags and, at level 2, the
  destination flags, in addition to the existing ones.
- `sandbox-capabilities`: discovery of the provider and destination flags.
- `agent-profile-diagnostics`: the doctor warning for selections without a
  `providers` key.

## Impact

- `src/project_sandbox_tui/config.py`: `providers` on `Defaults`,
  `AgentProfile`, `Action` and `ResolvedSetup`; `Network.allow_destinations`;
  validation; the commented config template.
- `src/project_sandbox_tui/sandbox.py`: `LaunchSpec.providers` (serialized with
  queued jobs) and the argv for projects without a level.
- `src/project_sandbox_tui/security.py`: `level_flags`, `level_hint`, hints for
  the managed provider flags.
- `src/project_sandbox_tui/catalogue.py`: provider derivation for rows.
- `src/project_sandbox_tui/capabilities.py`: probe and cache (cache version 3).
- `src/project_sandbox_tui/commit_summary.py`: provider flags for the commit
  review run.
- `src/project_sandbox_tui/doctor.py`, `screens/launch.py`,
  `screens/profiles.py`, `settings.py`, `setup_wizard.py`.
- Docs: `docs/configuration.md`, `docs/models.md`, `docs/usage.md`, the
  `sbx-tui-config` and `sbx-tui-safety` skills, `CHANGELOG.md`.
- Depends on `support-project-sandbox-0-5`.
