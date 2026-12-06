# session-admission Specification

## Purpose

Coordinate concurrent session launches in one jj repository so an active ancestor and descendant cannot both be admitted by the TUI.

## Requirements

### Requirement: Check related revisions at launch

The TUI SHALL check every interactive, external-terminal, host, background and workflow session at reservation time against active TUI jobs and observed running launcher sessions in the same repository. It SHALL block equal targets, equal revision IDs and ancestry in either direction, including through merges. A blocked immediate launch SHALL identify the requested target, the active target and their relationship.

#### Scenario: Active ancestor

- **WHEN** a host agent runs on a grandparent of a requested bookmark
- **THEN** the TUI identifies the ancestor and prevents the session from starting.

#### Scenario: Active descendant

- **WHEN** a running external launcher session is observable on a descendant of the requested target
- **THEN** the TUI identifies the descendant and prevents the session from starting.

#### Scenario: Aliases and working copy

- **WHEN** the repository working copy or a differently named bookmark resolves to the same revision as an active target
- **THEN** the TUI blocks the launch.

#### Scenario: Siblings

- **WHEN** two targets share an ancestor but neither is reachable from the other
- **THEN** either can start while the other runs, subject to existing launch limits.

#### Scenario: Concurrent reservations

- **WHEN** two TUI instances attempt to reserve related targets concurrently
- **THEN** at most one session starts while the other is active.

### Requirement: Defer queued launches

The dispatcher SHALL recheck admission before each queued launch, including workflow steps, and preserve pending work while blocked.

#### Scenario: Retry after a related run

- **WHEN** a related session blocks a queued task
- **THEN** the task stays pending in its original position without consuming an attempt, unrelated eligible queues can proceed, and the dispatcher retries after the blocker ends.
