# Tasks

## 1. Configuration and discovery

- [ ] 1.1 Add `Sandbox.persist_agent_history` and the optional `AgentProfile.persist_agent_history` to `config.py`, the config template and `settings.py`; verify with `tests/test_config.py` and `tests/test_settings.py`
- [ ] 1.2 Add `Capabilities.persist_history` (probe, save, load, cache version bump, fallback assumes present) and the flag to the fake launcher's help; verify with a `tests/test_capabilities.py` case for "Launcher without the flag"

## 2. Launch arguments

- [ ] 2.1 Resolve the effective value into `ResolvedSetup` and `LaunchSpec.persist_history` (with `to_dict` / `from_dict`), and add the flag in `build_argv` for Claude only; verify with `tests/test_sandbox.py` cases for "Default", "Profile turns it on", "Profile turns it off", "Unsupervised Claude run" and "Codex launch"
- [ ] 2.2 Keep the flag out of commit summary runs and refuse a commit review profile that carries it in `extra_args`; verify with a `tests/test_commit_summary.py` case for "Setting enabled"

## 3. Visibility

- [ ] 3.1 Show the history mode in the launch preview and dry-run output; verify with a `tests/test_launch_choices.py` case for "Preview with history kept"
- [ ] 3.2 Add the doctor lines (enabled where, enabled through `extra_args`, temporary with a Claude selection); verify with `tests/test_doctor.py` including "Doctor after upgrading"
- [ ] 3.3 Show and edit the profile override in the profiles screen; verify with `tests/test_profiles.py`

## 4. Documentation

- [ ] 4.1 Document the setting in `docs/configuration.md` and `docs/sessions.md`, describe the shared-memory risk in the `sbx-tui-safety` skill, and add the CHANGELOG entry; verify with `scripts/test.sh tests/test_docs_examples.py`
