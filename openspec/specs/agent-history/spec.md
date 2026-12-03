# agent-history Specification

## Purpose

Lets a project or profile keep Claude transcripts and project memory across
sandbox sessions and shows when a launch will keep that history.

## Requirements

### Requirement: History setting
`sandbox.persist_agent_history` SHALL be a boolean that defaults to false.
`profiles.NAME.persist_agent_history` SHALL be an optional boolean that
overrides it for launches of that profile. Persona selections and custom
launches SHALL use the `[sandbox]` value.

#### Scenario: Default
- **GIVEN** no history setting is configured
- **WHEN** the user starts a Claude launch
- **THEN** the launcher arguments contain no `--persist-agent-history`

#### Scenario: Profile turns it on
- **GIVEN** `sandbox.persist_agent_history = false` and `[profiles.pair] agent = "claude"` with `persist_agent_history = true`
- **WHEN** the user launches profile `pair`
- **THEN** the launcher arguments contain `--persist-agent-history`

#### Scenario: Profile turns it off
- **GIVEN** `sandbox.persist_agent_history = true` and `[profiles.review] agent = "claude"` with `persist_agent_history = false`
- **WHEN** the user launches profile `review`
- **THEN** the launcher arguments contain no `--persist-agent-history`

### Requirement: Only Claude launches keep history
sbx-tui SHALL add `--persist-agent-history` only when the effective setting is
true and the launch's agent is Claude, for interactive and unsupervised
launches alike. Queued jobs SHALL store the value resolved when they were
queued.

#### Scenario: Unsupervised Claude run
- **GIVEN** `sandbox.persist_agent_history = true`
- **WHEN** the user starts an unsupervised Claude run
- **THEN** the launcher arguments contain `--persist-agent-history`

#### Scenario: Codex launch
- **GIVEN** `sandbox.persist_agent_history = true`
- **WHEN** the user starts a Codex launch
- **THEN** the launcher arguments contain no `--persist-agent-history`

### Requirement: Commit review never keeps history
A commit summary run SHALL NOT receive `--persist-agent-history`, whatever the
settings are, and SHALL be refused when its profile's extra arguments contain
the flag.

#### Scenario: Setting enabled
- **GIVEN** `sandbox.persist_agent_history = true` and commit review uses Claude
- **WHEN** the user summarizes commits
- **THEN** the run's launcher arguments contain no `--persist-agent-history`

### Requirement: History mode is visible
The launch preview SHALL say for a Claude launch whether history is kept.
Doctor SHALL list the settings that enable it, including
`--persist-agent-history` found in `sandbox.extra_args` or a profile's
`extra_args`, and SHALL say that history is temporary when nothing enables it
and a Claude selection is configured.

#### Scenario: Preview with history kept
- **GIVEN** the effective setting is true
- **WHEN** the user previews a Claude launch
- **THEN** the preview says that Claude history is kept

#### Scenario: Doctor after upgrading
- **GIVEN** `defaults.agent = "claude"` and no history setting
- **WHEN** the user runs `sbx-tui doctor`
- **THEN** doctor says that Claude history is temporary and names `sandbox.persist_agent_history`
