# Tasks

## 1. Configuration

- [x] 1.1 Add `providers` (optional list, `None` = key absent) to `Defaults`, `AgentProfile` and `Action` in `config.py` with validation, and carry it through `ActionSettings` / `ResolvedSetup`; verify with `tests/test_config.py` cases for "Valid profile", "Unknown provider" and "Persona action"
- [x] 1.2 Add `Network.allow_destinations` with `HOST:PORT` validation (bracketed IPv6, port range) and the commented template entry; verify with `tests/test_config.py` cases for "Missing port" and a bracketed IPv6 entry
- [x] 1.3 Make `sbx-tui config set/unset/list` handle `profiles.NAME.providers`, `defaults.providers` and `network.allow_destinations`; verify with `tests/test_settings.py`

## 2. Capability discovery

- [x] 2.1 Add `provider_flags` and `destination_flag` to `Capabilities` (probe with `has_option`, save, load, `CACHE_VERSION = 3`, fallback assumes present) and add the flags to the fake launcher's help; verify with `tests/test_capabilities.py` cases for "Launcher without provider flags" and "Cache from an earlier sbx-tui"

## 3. Launch arguments

- [x] 3.1 Add `catalogue.row_providers(cfg, row)` and resolve persona selections through it; verify with `tests/test_catalogue.py` that every built-in row yields no provider and that a test-only direct Pi row yields its vendor
- [x] 3.2 Add `LaunchSpec.providers` with `to_dict` / `from_dict` and fill it in `LaunchSpec.from_setup`; verify with `tests/test_sandbox.py` round-trip and "Job queued before the setting existed"
- [x] 3.3 Implement `security.provider_flags` and call it from `level_flags` and the no-level branch of `build_argv`; verify with `tests/test_security.py` and `tests/test_sandbox.py` cases for every scenario of "Provider flags follow the egress mode"
- [x] 3.4 Emit `--allow-destination` at level 2 and without a level, not behind an Internet proxy; verify with `tests/test_security.py` cases for "Database port at level 2" and "Not at level 3"
- [x] 3.5 Pass provider flags to commit summary runs and keep `--allow-destination` out; verify with a `tests/test_commit_summary.py` case for "Direct OpenCode commit review with the firewall backend"

## 4. User interface

- [x] 4.1 Extend `level_hint` and the dry-run preview with provider and destination flags and the "no model provider is reachable" text; verify with `tests/test_security.py` and a `tests/test_launch_choices.py` case for "Direct Pi launch without providers"
- [x] 4.2 Add the providers field to the custom launch form (shown for Pi, OpenCode and Bash without the gateway) and remember it in `LastUsed`; verify with `tests/test_launch_choices.py` Pilot cases for "Custom Pi launch" and "Custom Claude launch"
- [x] 4.3 Show and edit `providers` in the profiles screen; verify with `tests/test_profiles.py`

## 5. Diagnostics and setup

- [x] 5.1 Add the doctor warning for selections without a `providers` key; verify with `tests/test_doctor.py` cases for "Direct Pi profile to migrate", "Deliberately no provider", "Gateway profile" and "Bash profile"
- [x] 5.2 Make `sbx-setup-wizard` write `providers` for direct Pi and OpenCode profiles it creates, and include the setting in `capabilities.setup_summary`; verify with `tests/test_setup_wizard.py`
- [x] 5.3 Update the hints of the managed `--allow-anthropic`, `--allow-openai` and `--allow-destination` flags to name the new settings; verify with `tests/test_security.py`

## 6. Documentation

- [x] 6.1 Document `providers` and `network.allow_destinations` in `docs/configuration.md` (settings tables, level table, full example) and `docs/models.md`; verify with `scripts/test.sh tests/test_docs_examples.py`
- [x] 6.2 Update the `sbx-tui-config` and `sbx-tui-safety` skills with guidance on when to open a provider, and add the CHANGELOG entry with the profile migration step

## 7. Integration check

- [x] 7.1 With project-sandbox 0.5.0, run a direct Pi or OpenCode profile at level 2 with and without `providers` and confirm from the launcher's dry-run output that the provider hosts are admitted only with the setting
