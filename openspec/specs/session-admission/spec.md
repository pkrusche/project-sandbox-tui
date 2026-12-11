# session-admission Specification

## Purpose

Coordinate concurrent session launches in one jj repository, allowing bookmarks to start from protected main or share an immutable starting revision.

## Requirements

### Requirement: Check related revisions at launch

The TUI SHALL check every interactive, external-terminal, host, background and workflow session at reservation time against active TUI jobs and observed running launcher sessions in the same repository. It SHALL block equal targets. By default it SHALL also block equal mutable revision IDs and ancestry in either direction when the ancestor is mutable, including through merges. Immutability SHALL follow jj's `immutable()` revset. Two feature bookmarks MAY share the tip of the protected main bookmark as their base, even when it is mutable. The relationship check SHALL still apply to sessions targeting the working copy or main itself. A blocked immediate launch SHALL identify the requested target, the active target and their relationship.

#### Scenario: Active ancestor

- **WHEN** a host agent runs on a mutable grandparent of a requested bookmark
- **THEN** the TUI identifies the ancestor and prevents the session from starting.

#### Scenario: Active descendant

- **WHEN** a running external launcher session is observable on a descendant of the requested mutable target
- **THEN** the TUI identifies the descendant and prevents the session from starting.

#### Scenario: Aliases and working copy

- **WHEN** the repository working copy or a differently named bookmark resolves to the same mutable revision as an active target
- **THEN** the TUI blocks the launch.

#### Scenario: Siblings

- **WHEN** two targets share an ancestor but neither is reachable from the other
- **THEN** either can start while the other runs, subject to existing launch limits.

#### Scenario: Fresh bookmarks on an immutable revision

- **WHEN** two bookmarks point to the same immutable revision, or one has advanced from it
- **THEN** either can start while the other runs, subject to existing launch limits.

#### Scenario: Feature bookmarks on unpushed main

- **WHEN** two feature bookmarks point to the mutable tip of the configured or detected main bookmark, or one has advanced from it
- **THEN** either can start while the other runs, subject to existing launch limits.

#### Scenario: Related-session protection disabled

- **WHEN** `project.protect_related_sessions` is false
- **THEN** admission skips revision relationship checks and continues to block duplicate sessions on the same target.

#### Scenario: Concurrent reservations

- **WHEN** two TUI instances attempt to reserve targets concurrently that conflict under the configured protection
- **THEN** at most one session starts while the other is active.

### Requirement: Defer queued launches

The dispatcher SHALL recheck admission before each queued launch, including workflow steps, and preserve pending work while blocked.

#### Scenario: Retry after a related run

- **WHEN** a related session blocks a queued task
- **THEN** the task stays pending in its original position without consuming an attempt, unrelated eligible queues can proceed, and the dispatcher retries after the blocker ends.
