# Design

## Context

JobManager checks the exact target under the repository jobs lock. Several launch callbacks request launcher records for only the selected name. The same busy helper also protects non-launch operations. Queue dispatch already defers work on a busy bookmark.

## Goals / Non-Goals

Serialize related active launches across cooperating TUI instances. Preserve existing queue ordering, launch limits and exact-target protection. Kept-workspace lifecycle changes and enforcement inside standalone launchers are outside this change.

## Decisions

- Introduce a launch-specific admission check shared by manual starts and dispatch. Retain exact-target checks for workspace management and cancellation. An early UI check can explain a blocker, but the final decision belongs under the jobs lock after reloading live jobs and before staging or spawning. Keep the lock through publication of the reservation.
- Combine current repo-scoped TUI jobs with fresh launcher records. Use the repository's full bookmark/workspace mapping, including its own working copy. Count host jobs and accepted sessions using the existing liveness rules. Keep queue idempotency checks ahead of admission so retries can find an existing job.
- Add a read-only JjBackend graph query using safely quoted exact bookmark names and an explicit working-copy selector for @. Compare current commit IDs and all reachable ancestors and descendants, including merge parents. The existing nearest-bookmarked-ancestor query can miss a blocker. Skip graph lookup when there are no other active targets. With active targets, an ambiguous or unresolved revision or query failure defers launch with a diagnostic. Retry from fresh state.
- Keep blocked queued tasks pending without pinning their base revision or pausing other queues. Apply the repository's existing queue-on-busy behavior to eligible background requests. Interactive requests receive the reason immediately.

## Risks / Trade-offs

A long-running session on a common ancestor can defer many launches. Keep graph queries batched and avoid holding the jobs lock for UI work. Standalone launchers and external bookmark moves do not acquire the TUI lock, so external activity can only be checked as observed. Sequential edits of an ancestor after a descendant session exits remain possible.
