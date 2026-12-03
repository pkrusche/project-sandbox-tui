# Tasks

## 1. Dependency and version checks

- [x] 1.1 Set `project-sandbox>=0.5,<0.6` in `pyproject.toml` and refresh `uv.lock`; verify with `uv sync --locked` and `scripts/test.sh tests/test_packaging.py`
- [x] 1.2 Set `MIN_PROJECT_SANDBOX = (0, 5, 0)` in `doctor.py` and update the version strings in the doctor tests; verify with `tests/test_doctor.py` cases for "Launcher from the 0.4 line" and "Current launcher"
- [x] 1.3 Verify host availability rules still load from the 0.5.0 package (`config_agents.available_agents`, `_agent_host_paths`) with the existing `tests/test_capabilities.py` cases run against the locked dependency

## 2. Managed flags

- [x] 2.1 Add `--allow-anthropic`, `--allow-openai` and `--allow-destination` to `MANAGED_FLAGS` with hints in `security.py`; verify with `tests/test_security.py` cases for "Provider flag in profile arguments" and "Destination flag in shared arguments", including the abbreviations `--allow-anth` and `--allow-dest`
- [x] 2.2 Verify commit review refuses a profile whose extra arguments contain `--allow-openai`, with a `tests/test_commit_summary.py` case

## 3. Compatibility checks against the real launcher

- [x] 3.1 Run the container smoke test (`tests/test_container_smoke.py`) with project-sandbox 0.5.0 on one runtime, including a background run with run feedback, to confirm the feedback mounts pass the stricter mount validation
  - 2026-12-02, Docker Desktop 29.10.1: `test_real_bash_container_lifecycle` (background run publishing feedback, both skill copies mounted, read-only context) and `test_real_commit_summary_mount_boundary` passed. `test_real_gateway_at_level_3` failed only because host port 3129 was held by an egress sidecar running on Apple Containers; rerun alone on Apple Containers 1.7.1, it passed.
- [x] 3.2 Update the launcher version in the CI container smoke job and in `docs/development.md` to 0.5.0

## 4. Documentation

- [x] 4.1 Update minimum versions in `README.md`, `docs/usage.md`, `docs/configuration.md` and `docs/development.md`; verify with `scripts/test.sh tests/test_docs_examples.py`
- [x] 4.2 Document the 0.5.0 firewall semantics in `docs/configuration.md` (level table, `network.extra_domains`, `network.allow_github`, providers for Pi, OpenCode and Bash) and in the `sbx-tui-safety` and `sbx-tui-config` skills
- [x] 4.3 Add an upgrade section to `CHANGELOG.md`: launcher upgrade, one image rebuild, `--no-build`, temporary Claude history, newly refused `extra_args`
