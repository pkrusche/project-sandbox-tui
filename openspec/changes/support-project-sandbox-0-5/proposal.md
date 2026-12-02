# Proposal

## Why

project-sandbox 0.5.0 changes what the firewall admits, adds launcher flags that
widen egress, and requires images to be rebuilt. sbx-tui pins
`project-sandbox>=0.4.2,<0.5`, so it cannot be installed with 0.5.0, and its
security levels do not know the new flags: `--allow-anthropic`, `--allow-openai`
and `--allow-destination` in `extra_args` would pass through at levels 2 to 5.

## What Changes

- **BREAKING** The `project-sandbox` dependency becomes `>=0.5,<0.6` and
  `sbx-tui doctor` requires launcher 0.5.0 or newer.
- `--allow-anthropic`, `--allow-openai` and `--allow-destination` join the flags
  that security levels own. With a level in effect they are refused in
  `sandbox.extra_args`, profile `extra_args` and custom CLI arguments, and
  commit review refuses profiles that carry them.
- Documentation states the 0.5.0 behaviour that sbx-tui passes through
  unchanged:
  - `network.extra_domains` admits public addresses on TCP 443 only; names that
    resolve to private addresses are dropped by the launcher.
  - `network.allow_github` no longer admits Git over SSH or GitHub's published
    IP ranges.
  - Pi, OpenCode and Bash reach no model provider in firewall mode unless they
    use the agent gateway (the `add-firewall-provider-access` change adds the
    settings for direct access).
  - Images are rebuilt on the first launch after upgrading, and `--no-build` in
    `extra_args` is refused by the launcher until then.
  - Claude transcripts and project memory are temporary by default (the
    `add-agent-history-persistence` change adds the setting).
- The manual container smoke job and development docs use project-sandbox 0.5.0.

Out of scope: new settings for provider access, destinations, agent history,
session records and config-change reporting. Each has its own change, and all
of them build on this one.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `security-levels`: the list of flags that levels own gains the three new
  egress flags.
- `agent-profile-diagnostics`: doctor checks the launcher version against the
  new minimum.

## Impact

- `pyproject.toml`, `uv.lock`: dependency range and lock.
- `src/project_sandbox_tui/security.py`: `MANAGED_FLAGS` and `_HINTS`.
- `src/project_sandbox_tui/doctor.py`: `MIN_PROJECT_SANDBOX = (0, 5, 0)`.
- `src/project_sandbox_tui/sandbox.py`: the `gateway_model` comment that cites
  0.4.1.
- Tests that assert version strings or the managed flag list.
- Docs: `README.md`, `docs/usage.md`, `docs/configuration.md`,
  `docs/development.md`, `docs/models.md`, the bundled `sbx-tui-config` and
  `sbx-tui-safety` skills, `CHANGELOG.md`.
- `.github/workflows/ci.yml`: launcher version of the container smoke job.
- Users with a launcher older than 0.5.0 in `sandbox.command` get a doctor
  failure. Launches are not blocked by version alone.
