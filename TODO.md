# TODO: project-sandbox 0.5.0

Five OpenSpec changes under `openspec/changes/` adapt sbx-tui to
project-sandbox 0.5.0. All are proposed and validated; none is implemented.
Apply each with the OpenSpec apply workflow, in the order below.

## Implementation order

1. [ ] `support-project-sandbox-0-5`: dependency `>=0.5,<0.6`, doctor minimum
   0.5.0, `--allow-anthropic`, `--allow-openai` and `--allow-destination`
   become level-managed flags, docs for the changed firewall behaviour.
   Everything else depends on this.
2. [ ] `add-firewall-provider-access`: `providers` on defaults, profiles and
   own-agent actions, derivation for persona rows, doctor migration warning,
   `network.allow_destinations`. Ship in the same release as step 1; between
   the two, direct Pi and OpenCode profiles cannot reach a provider under a
   level.
3. [ ] `add-agent-history-persistence`: `sandbox.persist_agent_history` (off
   by default) with a per-profile override. Small and independent of steps 4
   and 5.
4. [ ] `adopt-session-records-v2`: `--caller-id` correlation, preparing phase,
   status from the summary's `outcome`, cancelling through `sessions stop`.
5. [ ] `surface-session-findings`: config changes and capture results in
   notifications, history and review; a failed capture stops a workflow.
   Builds on the summary reading from step 4.

Steps 1 and 2 are the minimum for a release that moves the pin. Steps 3 to 5
can follow in later releases.

## Notes that span changes

- **Capability cache version.** Steps 2, 3 and 4 each add a field to
  `Capabilities` (`provider_flags` and `destination_flag`, `persist_history`,
  `caller_id`). Bump `CACHE_VERSION` once per release, not once per change.
- **Fake launcher.** Steps 2 to 5 each extend `tests/fake_project_sandbox.py`
  (new help options, version 2 records and summaries, `sessions stop`,
  findings). Keep the additions compatible with each other.
- **`LaunchSpec` serialization.** Steps 2 and 3 add fields (`providers`,
  `persist_history`) that queued jobs store. Jobs queued before the change
  must still load and run with empty values.
- **Interim hint text.** Step 1 adds hints for the newly managed flags that
  name settings from step 2. If step 2 slips to a later release, use the
  interim wording described in step 1's design (D2).
- **CHANGELOG.** Each change has its own entry; step 1 carries the upgrade
  section (launcher upgrade, one image rebuild, `--no-build`, temporary
  Claude history, newly refused `extra_args`).

## Decisions taken

- Persona selections derive providers from the provider row; profiles use an
  explicit `providers` setting, and doctor warns about profiles to migrate.
  With today's built-in rows the derivation adds no flag: Claude Code, Codex,
  Copilot and gateway rows need none.
- Claude history stays temporary by default, matching the launcher.
- Provider flags are emitted at levels 3 to 5 when `security.egress` is
  `firewall`, because the provider is the agent API of a direct Pi or OpenCode
  launch. Sidecar, Internet proxy, gateway and level 1 launches get none.
- Config changes inform and do not block; only a failed capture stops a
  workflow.

## Open questions

- [ ] **Custom launch providers field** (step 2, design D4): ship the form
  field, or require a profile for direct Pi and OpenCode launches at first?
- [ ] **Unresolved stop on Apple container and Podman** (step 4): offer the
  raw runtime stop for interactive sessions, or keep "stop it from its
  terminal"?
- [ ] **Bookmark marker lifetime** (step 5): clear it when the review screen
  was opened, or only when the run record is cleared?

## To verify against a real 0.5.0 launcher

These came from reading the launcher source, not from running it.

- [ ] Feedback mounts (`/run/sbx-feedback`, the skills targets) pass the
  stricter mount validation (step 1, task 3.1).
- [ ] Host availability rules still load through
  `config_agents.available_agents` and `_agent_host_paths` (step 1, task 1.3).
- [ ] A direct Pi or OpenCode profile reaches its provider only with
  `providers` set (step 2, task 7.1).
- [ ] `sessions stop` on Docker or Colima captures the work and the run ends
  as interrupted; note which runtimes report unresolved (step 4, task 4.2).
- [ ] Which `capture.status` the launcher reports when it skips capture for a
  nested `.git` or `.jj` at level 4 or 5. The spec blocks workflows on
  `failed` only; extend the rule if the launcher reports `unknown` (step 5,
  task 4.2 and design D2).
- [ ] The copy in `../project-sandboxer` has no `v0.5.0` tag yet. Re-check the
  changelog against the tagged release before step 1 ships.

## Not affected

Devcontainer removal, per-session firewall policy mounts, the private build
context, the gateway session-ID header and the launcher's e2e script changes
need no change in sbx-tui.
