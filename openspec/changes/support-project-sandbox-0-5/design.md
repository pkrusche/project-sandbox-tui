# Design

## Context

- `security.py` holds `MANAGED_FLAGS`; `managed_conflicts` matches a flag and
  every unambiguous argparse abbreviation of it, and `security_problems`
  refuses a launch whose extra arguments contain one. `commit_summary.py`
  reuses `managed_conflicts` to reject widening profile arguments.
- `capabilities.py` imports `project_sandbox.config_agents.available_agents`
  and `_agent_host_paths` when the importable package has the launcher's
  version. Both still exist in 0.5.0 with the same signatures.
- `feedback_transport.mounts` binds the run directory at `/run/sbx-feedback`
  and the skill under `/home/agent/.agents/skills` and
  `/home/agent/.claude/skills`. None of these overlaps a target that 0.5.0
  protects (`/run/project-sandbox-firewall-init`, `/project-sandbox-*`,
  `/workspace/.project-sandbox`, system paths), and the sources live in
  sbx-tui's own state directory, outside the launcher's private state tree.
- sbx-tui passes neither `--no-build` nor any devcontainer option.

## Goals / Non-Goals

**Goals:**
- sbx-tui installs and runs with project-sandbox 0.5.x without widening any
  security level.
- Users learn about changed network behaviour from the docs and changelog
  before a launch fails.

**Non-Goals:**
- Supporting 0.4.x and 0.5.x launchers at the same time.
- Any new config key.

## Decisions

### D1 Raise the minimum to 0.5.0 instead of supporting both lines
The firewall semantics differ between the lines (implicit providers, IP ranges
for GitHub), so one set of level descriptions cannot be correct for both. The
package pin already forces one line.
*Alternative:* keep `>=0.4.2,<0.6` and branch on the launcher version in
`level_hint` and the docs. Rejected: two security descriptions to maintain for
a launcher line that receives no fixes.

### D2 The new flags are managed, with hints that name the future settings
`--allow-anthropic` and `--allow-openai` get the hint "use the profile's
`providers` setting"; `--allow-destination` gets "use
`network.allow_destinations` with level 2". Until
`add-firewall-provider-access` lands, the hints say that Pi and OpenCode need
the agent gateway under a level. The two changes are meant to ship in one
release; if they do not, the hint text in this change is the interim wording.
*Alternative:* leave the flags unmanaged until the settings exist. Rejected:
that leaves a release in which a profile can open provider hosts at level 5.

### D3 Version check stays in doctor
`MIN_PROJECT_SANDBOX` is only a doctor check today, and launches rely on
capability discovery. This stays: an older launcher in `sandbox.command` fails
doctor with the upgrade hint, and the launcher itself rejects flags it does not
know.

## Risks / Trade-offs

- A 0.4.x launcher configured through `sandbox.command` keeps working with
  0.4 firewall semantics while the docs describe 0.5 → doctor reports the
  version as a failure.
- The first launch after upgrading rebuilds the image, which can exceed the
  external-session grace period on slow builds → documented; the existing
  grace period already covers image builds.

## Migration Plan

1. Release notes tell users to upgrade the launcher (`uv tool upgrade
   project-sandbox`) and expect one rebuild per image.
2. Users with `--allow-anthropic`, `--allow-openai` or `--allow-destination` in
   `extra_args` under a security level remove them; `sbx-tui doctor` names the
   setting.
