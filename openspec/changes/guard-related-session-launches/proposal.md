# Proposal

## Why

A session editing a mutable jj ancestor can rebase another session's work while that session is running. The existing busy check covers two launches on one bookmark but misses related revisions.

## What Changes

- At launch, check for an active session on the same revision or anywhere above or below it in the same repository.
- Identify the blocking target to the operator. Let queued work wait and unrelated branches continue.
- Apply the rule to TUI launches across instances, including host agents and workflows.

## Capabilities

### New Capabilities

- `session-admission` governs which active targets can run concurrently.

### Modified Capabilities

## Impact

Affects jj revision lookup, session discovery, launch reservation and queue dispatch. Sequential edits in a kept workspace can still rewrite earlier work. Changing how the launcher captures or advances kept workspaces is a separate proposal.
