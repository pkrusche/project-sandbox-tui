# Design

## Context

- The launcher keeps Claude history per project path under its own state
  directory (`mounts/projects/<hash>/history/claude_projects/`). With
  `--persist-agent-history` it mounts that directory read-write, in
  interactive and headless sessions. The flag is accepted for every agent but
  only Claude history is affected. Existing saved history stays on the host
  when the flag is omitted.
- All sessions of a project share the directory, whatever their bookmark or
  security level.
- sbx-tui does not resume agent sessions itself; workflow continuation uses its
  own run feedback state.

## Goals / Non-Goals

**Goals:**
- One visible setting to keep Claude history, off by default.
- Profiles can differ, for example an interactive profile that keeps history
  and a review profile that does not.

**Non-Goals:**
- Persisting history for other agents.
- Managing, listing or deleting the saved history.
- Per-bookmark history.

## Decisions

### D1 A boolean on `[sandbox]` with a per-profile override
`sandbox.persist_agent_history` sets the project or user default;
`profiles.NAME.persist_agent_history` overrides it in either direction.
Persona selections and custom launches use the `[sandbox]` value.
*Alternative:* a three-valued setting (`off`, `interactive`, `all`) so that
unsupervised runs cannot write memory. Not chosen: a profile already separates
those uses, and the launcher treats both modes alike.

### D2 Only Claude launches get the flag
`build_argv` adds the flag when the effective value is true and the agent is
`claude`. For other agents it would be a no-op that suggests otherwise in
previews.

### D3 Commit review is excluded
Commit summary runs analyse untrusted patches in an isolated workspace. They
must not read or write memory shared with working sessions.

### D4 The flag stays allowed in `extra_args`
It is not a network or VCS flag, so security levels do not own it. Doctor
reports it there as "history kept through extra_args" so that both routes are
visible in one place.

### D5 Discovery
`Capabilities.persist_history` comes from `--help`. When discovery succeeded
and the flag is missing, sbx-tui omits it and the preview says the launcher
keeps history by its own default. A fallback snapshot assumes the flag exists.

## Risks / Trade-offs

- Shared memory is a channel between sessions: a session at a low level can
  write memory that a later session reads → off by default, shown in the
  preview and doctor, described in the `sbx-tui-safety` skill, and never used
  for commit review.
- Users expect history after upgrading and do not find it → changelog entry
  and a doctor information line that names the setting when it is off and a
  Claude selection exists.
