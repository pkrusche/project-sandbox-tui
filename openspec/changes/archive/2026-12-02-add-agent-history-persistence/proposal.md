# Proposal

## Why

Since project-sandbox 0.5.0, Claude transcripts and project memory are
temporary unless a launch passes `--persist-agent-history`. Users who relied on
`/resume` or on Claude's project memory across sandbox sessions lose both after
upgrading, and sbx-tui has no setting for the flag. Passing it through
`extra_args` works but applies to every agent and mode of a profile and is not
visible in previews.

## What Changes

- New `sandbox.persist_agent_history` (boolean, default `false`) and an
  optional per-profile override `profiles.NAME.persist_agent_history`.
- When the effective value is true, Claude launches (interactive and
  unsupervised) get `--persist-agent-history`. Other agents never get it: the
  launcher persists Claude history only.
- Commit review runs never get the flag.
- The launch preview says whether Claude history is kept, and `sbx-tui doctor`
  lists where it is enabled.
- Capability discovery records whether the launcher has the flag; it is left
  out for a launcher without it.

The default matches the launcher: history stays temporary until a user opts in.

## Capabilities

### New Capabilities

- `agent-history`: the setting, its per-profile override, which launches get
  the flag, and how previews and doctor show it.

### Modified Capabilities

- `sandbox-capabilities`: discovery of `--persist-agent-history`.

## Impact

- `src/project_sandbox_tui/config.py`: `Sandbox.persist_agent_history`,
  `AgentProfile.persist_agent_history` (`None` = inherit), the config template.
- `src/project_sandbox_tui/sandbox.py`: `LaunchSpec.persist_history` and
  `build_argv`.
- `src/project_sandbox_tui/capabilities.py`: probe and cache field.
- `src/project_sandbox_tui/commit_summary.py`: keep the flag out.
- `src/project_sandbox_tui/doctor.py`, `screens/launch.py`,
  `screens/profiles.py`, `settings.py`.
- Docs: `docs/configuration.md`, `docs/sessions.md`, the `sbx-tui-config` and
  `sbx-tui-safety` skills, `CHANGELOG.md`.
- Depends on `support-project-sandbox-0-5`. If it lands together with
  `add-firewall-provider-access`, both bump the capability cache version once.
