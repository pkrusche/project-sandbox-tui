# Pre-release TODO for 0.5.0

Issues identified during the pre-release review for `0.5.0`. Fix the blockers
and resolve the open items below before running `scripts/make-release.sh` (and
remove `TODO.md` before tagging).

## Blockers (must fix before release)

- [x] **Fix stale security-level expectations in `tests/test_container_smoke.py`**
  Commit `bf3be488f105` (`add-firewall-sec-level`) inserted level 3 (firewall
  without automatic package sources) and shifted API-only egress from level 3 to
  level 4, but missed the opt-in container smoke suite:
  - `tests/test_container_smoke.py:293` (`test_real_commit_summary_mount_boundary`):
    still asserts `assert spec.level == 3`; `commit_summary.LEVEL` is now `4`.
  - `tests/test_container_smoke.py:372-415` (`test_real_gateway_at_level_3`):
    sets `cfg.security.level = 3` and `level=3` and asserts
    `"--egress=sidecar" in job.argv`. Level 3 now emits `--egress=firewall`;
    update the test (and name/log line) to level 4.
  - Because `scripts/make-release.sh` runs `scripts/e2e-test.sh`, both tests
    will fail during release unless fixed.

- [x] **Fix flaky cancel tests in `tests/test_app.py`**
  Observed failure during `scripts/test.sh` (parallel xdist):
  `tests/test_app.py::test_cancel_selected_runs[keys1]` failed at line 1856
  (`AssertionError` missing the second `SIGTERM`).
  - `SandboxTUI._cancel` (`src/project_sandbox_tui/app.py:3110`) runs as an
    async `@work(group="cancel")` worker calling
    `await asyncio.to_thread(self.jobs.cancel_selected, job, self.sessions)`.
  - Unlike `test_forgetting_an_interactive_stop_records_interruption`
    (`tests/test_app.py:3112`), which awaits `app.workers.wait_for_complete()`,
    these tests assert immediately after pressing `x` (or `y` on the confirm
    dialog):
    - `test_background_run_notifies_and_shows_log` (`tests/test_app.py:980`)
    - `test_cancel_clears_finished_and_forgets_on_third_press` (`tests/test_app.py:1789, 1798, 1800`)
    - `test_cancel_selected_runs` (`tests/test_app.py:1848, 1850, 1855, 1857`)
    - `test_cancel_confirmation_skips_replacement_runs_and_new_tasks` (`tests/test_app.py:1892`)
    - `test_forgetting_a_finished_run_records_its_outcome` (`tests/test_app.py:3087`)
  - Await `app.workers.wait_for_complete()` after cancel key presses in these
    tests so `scripts/test.sh` is deterministic under parallel load.

## Should fix / confirm before release

- [x] **Review `.project-sandbox-tui.toml` for stale settings**
  - Lines 101–104 and 146 still define `[profiles.check-gemini-argon]`
    (`model = "gemini-4-argon"`) and list `"gemini-4-argon"` under
    `[models].pi`, after `d67611642e07` (`remove-argon`) removed
    `gemini-4-argon` from the catalogue. Remove or confirm if kept on purpose.
  - Line 143 sets `[security] level = 3`. Before `bf3be488f105`, level 3 was
    API-only egress; level 3 is now firewall egress without package sources, and
    API-only is level 4. Confirm whether this repository should use `level = 4`
    or keep `level = 3`.
  - After editing `.project-sandbox-tui.toml`, re-verify
    `tests/test_docs_examples.py` and `tests/test_workflow.py` and re-trust the
    file locally with `sbx-tui --trust-config`.
  - Removed Argon, moved the default to level 4 to preserve API-only egress,
    and verified both test modules and local project config trust.

- [x] **Archive completed OpenSpec change and update stale specs**
  - `openspec/changes/guard-related-session-launches/` has all tasks checked
    off (`ae926e3856b4`), but is still unarchived and `session-admission` is not
    synced to `openspec/specs/`.
  - Update stale level-scale references in main specs after `bf3be488f105`:
    - `openspec/specs/agent-actions/spec.md:148`: still says `1 to 5` (now `1 to 6`).
    - `openspec/specs/agent-personas/spec.md:36`: still says `1 to 5` (now `1 to 6`).
    - `openspec/specs/security-levels/spec.md:127`: still says
      `suggests network.extra_domains with level 2` (implementation suggests
      `level 2 or 3`).

- [x] **Minor wording cleanups in bundled skill / templates**
  - `src/project_sandbox_tui/skills/sbx-tui-config/SKILL.md:176`: the
    `Save profiles` opening sentence lists `agent`, `model`, `effort`, `fast`,
    `gateway` and omits `providers` and `persist_agent_history` (both are
    covered earlier on lines 50–55). Also check whether the `[security] level = 3`
    example on line 134 should be `4` if intended as API-only.
  - Optional: `fast` comments in `src/project_sandbox_tui/config.py` (lines 89,
    2003, 2036), `src/project_sandbox_tui/skills/sbx-tui-config/SKILL.md`
    (line 34), `docs/configuration.md` (lines 227, 525), and `docs/usage.md`
    (line 572) still mention `project-sandbox >= 0.3.1` (factually true, though
    0.5.0 is now the minimum supported launcher).

## Release checklist

- [x] Run the full checks after fixing the items above:
  `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`,
  `uv run ty check`, `scripts/test.sh`, and `uv build`.
  All passed. Pytest reported 1,823 passed and 6 skipped. The built wheel's CLI
  and application import also worked in a clean environment with locked dependencies.
- [ ] Run the real container smoke suite (`scripts/e2e-test.sh`) after fixing
  `tests/test_container_smoke.py` (including the level-4 gateway test when an
  egress sidecar is available, and Colima stop test if applicable).
  The smoke script confirmed the launcher and jj versions in the review sandbox,
  then stopped because Docker and Podman were unavailable. All four smoke tests
  were collected separately, including `test_real_gateway_at_level_4`.
- [x] Confirm the `## [0.5.0]` release date in `CHANGELOG.md`. The entry
  matches the confirmed release date of 2026-12-06.
- [ ] Delete `TODO.md`, commit/push `main` to `origin`, and run
  `scripts/make-release.sh` from an empty jj working copy on immutable
  `main`/`main@origin`. The review sandbox lacks `gh` and SSH for `origin`.
