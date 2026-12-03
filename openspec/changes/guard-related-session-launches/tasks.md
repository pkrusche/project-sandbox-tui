## 1. Resolve active targets

- [ ] 1.1 Add the batched jj relationship query and isolated jj fixtures covering both directions, non-immediate ancestors, merge parents, aliases, @, siblings and ambiguous targets.
- [ ] 1.2 Collect all observable active targets for the repository using existing job and session liveness rules. Test external sessions and a same-named bookmark in another repository.

## 2. Enforce admission

- [ ] 2.1 Route interactive, host, external-terminal and background launch reservations through the shared check under the repository jobs lock. Surface the blocker and relationship.
- [ ] 2.2 Use the check for queued work and workflow steps. Preserve pending tasks, base selection and idempotent recovery. Continue dispatching unrelated eligible work.

## 3. Verify behavior

- [ ] 3.1 Race two job managers on related targets, verify only one starts and check that siblings can both start.
- [ ] 3.2 Exercise a blocked interactive launch and queue retry after completion, including a transient graph lookup failure. Verify unrelated workspace actions retain existing behavior.
- [ ] 3.3 Document launch and queue behavior and the kept-workspace limitation. Run scripts/test.sh and the development lint, formatting and type checks.
