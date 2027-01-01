# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

## [0.6.0] - 2027-01-01

- sbx-tui now requires project-sandbox 0.6.0 or newer. If you installed the
  launcher separately with uv, run `uv tool upgrade project-sandbox` and
  check the configured launcher with `sbx-tui doctor`.
- Select Google Antigravity (`agy`) in the launch form. The
  `antigravity` provider uses Gemini tiers and persona effort. Custom launches
  and profiles also offer Gemini models from `:update-models`.

## [0.5.1] - 2026-12-11

- Distinct bookmarks can run agents in parallel when they start on the protected
  main bookmark or the same immutable jj revision, including after one advances.
  This works with unpushed main commits. Set
  `project.protect_related_sessions = false` to allow concurrent sessions on
  distinct targets with related mutable revisions as well.

## [0.5.0] - 2026-12-06

### Upgrade to project-sandbox 0.5

- Upgrade the launcher to 0.5.0 or newer in the 0.5 series. Each sandbox
  image needs one rebuild. Remove `--no-build` until the rebuild finishes.
- Claude transcripts and project memory are temporary by default.
- Security levels now refuse `--allow-anthropic`, `--allow-openai` and
  `--allow-destination` in `extra_args`. The firewall admits extra
  domains on TCP 443 at public addresses and limits the GitHub allowance to
  HTTPS endpoints.

### Added

- Direct firewall launches can configure Anthropic or OpenAI with `providers`
  in `[defaults]`, `[profiles.NAME]`, own-agent `[actions.NAME]`, and the
  Custom launch form. Add the setting to existing Pi and OpenCode profiles
  that need a model provider. Levels 2 and 3 (and projects without a level)
  also support `network.allow_destinations` for public `HOST:PORT` pairs.
- Security level 3 (`3 · firewall without package sources`) runs with firewall
  egress, `network.extra_domains`, `network.allow_destinations`,
  `network.allow_github` and configured providers without automatically adding
  `project.build` package sources.
- Claude launches can opt into saved history with
  `sandbox.persist_agent_history` or a profile override.
- Session findings report configuration changes, capture and cleanup issues in
  notifications, bookmark markers, run details, op history and diff review.
  Failed capture pauses bookmark workflows and identifies the kept workspace.
- Related-session launch protection blocks starting a sandbox or host session
  while another session is active on the same revision or an ancestor or
  descendant (including aliases and `@`). Interactive and host launches name
  the blocking target and relationship; queued prompts and workflow steps wait
  in place and retry so unrelated queues continue.

### Changed

- **Breaking (security levels):** Security levels now run from 1 to 6,
  inserting level 3 (firewall without automatic package sources) and shifting
  API-only egress and VCS restrictions up by one: level 4 is API-only egress
  (including commit review and `planner`), level 5 adds
  `--vcs-access=read-only` (`reviewer`), and level 6 adds
  `--vcs-access=hidden`. Existing configurations and queued jobs use their
  stored numbers; update old levels 3, 4 and 5 to 4, 5 and 6 to retain their
  previous behavior.
- `project-sandbox` package dependency updated to `>=0.5,<0.6`, and
  `sbx-tui doctor` requires 0.5.0 or newer.
- Gateway/Gemini high-tier personas now use `gemini-4-neon` instead of
  `gemini-4-argon`.
- Run status follows the launcher's recorded outcome and reports the failure
  stage when available. Preparing sessions reserve their bookmark and display
  launcher phases (`preparing`, `stopping`, `finalizing`). `x` now asks the
  launcher to stop a known interactive sandbox session and checks its progress
  on subsequent presses.
- Run and queue detail views format structured feedback reports as field/value
  rows using JSON Pointer paths and JSON-encoded values.

### Fixed

- The first `x` on an unsupervised run sends SIGINT to the launcher process
  only. With a wrapper such as `uv run project-sandbox` in `sandbox.command`,
  the signal used to arrive twice and could abort the launcher's workspace
  capture, losing the run's work.
- The third `x` on an interactive or external session stops its container
  through the runtime when the launcher has not confirmed the stop. An
  interactive `bash` session ignores the launcher's SIGTERM and used to keep
  running after its record was forgotten. With `runtime = "colima"`, the stop
  targets the Colima profile's Docker context instead of asking you to stop the
  container yourself.
- `sbx-tui doctor` checks that the Colima profile selected for
  `runtime = "colima"` answers, instead of warning that it cannot verify it.
- Commit review accepts `--colima-profile` in shared and profile `extra_args`
  when `sandbox.runtime = "colima"`, so it runs on the same Colima profile as
  other launches instead of refusing to start.
- External sessions keep their bookmark reservation when a standalone launcher
  uses a different `--worktree-dir`. Finished sessions release their reservation
  even when they finish between refreshes and the TUI only sees the summary.
- Session tracking honors the launcher's process identity and keeps a new
  session in the same workspace distinct from the previous run. The generated
  caller ID takes precedence over shared and profile arguments.
- Feedback successor actions honor their explicit `providers` list, including
  an empty list. Launch commands and previews also account for egress and proxy
  choices in shared, profile and custom arguments when adding firewall allowances.

## [0.4.0] - 2026-11-24

### Added

- Share workflows as separately trusted `.project-sandbox-tui/workflows/NAME.toml`
  files, with namespaced `NAME/SHORT` actions and commands and an HTTPS or local
  `sbx-tui workflow import` command. `sbx-tui --trust-config` reviews repository
  config and workflow files one at a time, and `sbx-tui doctor` checks workflow
  trust, local persona dependencies and imported provenance. The bundled
  `spec-*` actions are now `spec/plan`, `spec/check`, `spec/implement` and
  `spec/chores`.
- `:` opens a scrollable command reference above the command prompt (`PageUp` /
  `PageDown`) listing keys, command syntax, configured commands, agent actions,
  built-in commands and aliases.
- `catalogue.providers` limits the provider rows that launch forms and the workflow
  picker offer (`[]`, the default, offers all). `sbx-setup-wizard` has a provider
  checklist and saves the selection there; `sbx-tui doctor` shows the other rows
  as hidden.

### Changed

- Gateway/Gemini tiers now run `gemini-4-neon` at medium and `gemini-4-argon` at
  high, giving the order hydrogen, neon, argon, carbon from fast to frontier.
- The Copilot/Fusion provider (`copilot-fusion`) replaces Copilot/Gemini. It
  launches Copilot with `--model=auto` at every tier so Copilot Fusion picks the
  model, using the routing profile from your Copilot configuration. Configs that
  name `copilot-gemini` must switch to another provider.
- Profiles with `gateway = true` and `defaults.gateway = true` now load when
  `network.agent_proxy` is empty, so shared project configs can offer gateway
  profiles that only some users' configs can serve. `sbx-tui doctor` warns about
  them; launching such a profile is refused and `defaults.gateway` has no effect.
- `project-sandbox` package dependency updated to `>=0.4.2,<0.5`.

### Fixed

- `Ctrl+C` pressed just after an interactive or host agent session or a `:!`
  command started no longer stops the TUI waiting for it or skips its exit prompt.
- External terminal launches (`tmux`, `zellij`, `screen`, custom) resolve bare
  executable names (such as `project-sandbox`) to absolute paths on sbx-tui's
  own `PATH`, so multiplexer windows use the same launcher install instead of a
  different one from the multiplexer server's `PATH`.

## [0.3.1] - 2026-11-23

### Fixed

- Missing state directory ancestors are created with owner-only permissions, even
  when the process umask is permissive.
- Initialization skips a skills location occupied by a file or symlink and
  installs skills in the other location when available. Host runs can use the
  staged feedback skill when neither local skills location is usable.

## [0.3.0] - 2026-11-22

### Added

- `:reorganise [BOOKMARK]` (alias `:reorganize`) opens the unsupervised launch
  form with a selectable persona, profile or custom setup and a pre-filled
  prompt to rebuild `main..BOOKMARK` as smaller commits aligned with its
  specification or implementation tasks, on a new `BOOKMARK-reorganised`
  bookmark created from main. `reorganise` is now a built-in name, so
  `[commands]` and `[actions]` entries cannot use it. See
  [reorganising a bookmark](docs/usage.md#reorganising-a-bookmark).
- Model catalogue, personas and security levels. Launch forms select a setup
  by **persona** (a provider row such as Codex, Claude Code, Gateway/Anthropic
  or Copilot/OpenAI plus a persona such as planner, checker, implementer,
  debugger, chore-runner or reviewer), a named profile, or custom settings.
  sbx-tui resolves the provider's tier model, effort and fast mode; a provider
  without the persona's tier is shown unavailable and never substituted.
  `[catalogue]` sets `default_provider`, the gateway rows' `gateway_agent` (pi
  or opencode) and `[catalogue.models.*]` tier overrides; `[personas.NAME]`
  overrides or adds personas. Catalogue models also lead the custom-mode model
  suggestions. See [models](docs/models.md).
- `[security] level` (1 to 5) compiles a project's isolation to launcher flags:
  1 no firewall, 2 firewall plus `project.build` package sources and
  `network.extra_domains`, 3 agent API only through `security.egress` (sidecar
  by default, or firewall), 4 and 5 add `--vcs-access=read-only` / `hidden`.
  Launch forms and the workflow picker show a per-job level field, red below the
  project default; `:NAME` asks before running an action below it. Levels the
  launcher cannot run are marked and refused. See
  [security levels](docs/configuration.md#security-levels).
- Actions accept `persona` and `level`. Workflow steps take their persona from
  the action, and the picker asks for a provider and level per step, so a
  workflow moves to another provider without config edits. Dry runs show each
  step's persona, provider, level and compiled flags.
- `network.build_proxy`, `build_no_proxy`, `build_ca_certs` and
  `no_internet_proxy_preflight` pass the launcher's build-proxy, build CA and
  proxy preflight flags at every level. `commit_review.provider` selects the
  commit reviewer's provider.
- Discovery reads the launcher's `--egress` modes (capabilities cache version 2;
  older caches refresh). Doctor reports level conflicts per config key, the
  egress backend and the sidecar's allowed hosts, and each provider's
  availability; the setup wizard's prompt lists providers, supported levels and
  personas, and the bundled skills describe them.
- The setup wizard uses the new `sbx-tui-safety` skill to discuss sandbox
  access for each task. Initialization and bookmark workspaces install it
  alongside `sbx-tui-config`.
- `sbx-setup-wizard` interviews the project owner with an installed host agent
  to set up profiles, actions and workflows. Profile agents come from launcher
  discovery with their sources (host credentials, token login, agent gateway),
  so one setup can combine them. The prompt carries the discovered VCS access
  modes and runtimes.
- Launcher capability discovery: supported agents and `--vcs-access` modes from
  the configured `sandbox.command`'s `--help`, and runtime status from its
  `doctor --json`. Results are cached per repository, and launches with settings
  the launcher does not support are refused before it runs.
- `project-sandbox` (>=0.4.1, <0.5) is now a package dependency, installed
  alongside sbx-tui. `sandbox.command` still selects the launcher used for runs.
- The log viewer wraps long lines (`w` toggles) and renders transcripts and
  coding agents' stdout as Markdown (`m` shows the raw text). Running coding
  agents open on captured stdout; `v` switches to the agent event log, where
  `j` / `k` select a record and `enter` opens it as formatted JSON.
- `:update-models [SOURCE]` refreshes model suggestions from the TUI, from
  models.dev, an HTTPS URL or a local file. `:doctor` appends the full
  `sbx-tui doctor` report to its comparison diagnostics.
- Commit review offers **Summarize commits** (`s`) to assess all pinned commits
  in one background sandbox run. Each commit shows a summary, complexity and
  potential harm with a reason. Results remain available for the TUI session;
  `[commit_review] profile` selects a named profile instead of the
  commit-reviewer persona. See [diff review](docs/usage.md#diff-review).
- `:init` runs the same setup as `sbx-tui --init` inside the TUI, shows the
  results and reloads configuration.
- Structured per-run agent feedback: atomic JSON progress/outcome reports, a
  standalone `sbx-report` helper, and a bundled reporting skill deployed through
  existing sandbox mounts and into host workspaces. Reports survive workspace
  deletion and remain distinct from process exit status.
- Retained feedback in task details and notifications, optional success-only
  queue progression, selected state handoff, and bounded retries/action routing
  with durable successor decisions.
- Reporting guidance in `--init` and read-only feedback diagnostics in `doctor`.
- Named project workflows can start with interactive or queued planning and
  advance through configured actions on success. Blocked reports guide users
  into an interactive session or workspace editor. The project config includes
  a spec-to-implementation workflow with checks and a structured commit summary.
  Each bookmark runs one workflow at a time.
- Workflow steps can wait for human review or run a named host command after
  review. The prompt queue opens the bookmark diff, shows host command logs,
  and supports terminating the current workflow with `X`.
- Agent actions accept `profile = "NAME"` to run with a saved agent profile,
  including its CLI args; it cannot be combined with the action's own `agent`,
  `model` or `effort`. Actions that set neither now use the profile the `i` / `r`
  launch forms would select (the first profile before any choice), including its
  CLI args or the remembered Custom CLI args. A missing named profile prompts
  for confirmation before a direct action uses the fallback. `doctor` lists
  actions with unknown profiles.
- `:workflow` now shows a picker with a profile for the planning action and each
  step before starting; `enter` starts, `esc` cancels. Fields start at the
  action's profile or own agent settings, else the launch forms' profile, and
  the dry-run preview shows each step's profile.
- `:config-profiles` shows whether a profile comes from the project config, the
  global config or both, and `ctrl+d` deletes it from the file that defines it
  after confirmation.
- The bundled `sbx-tui-config` skill is copied into each bookmark workspace
  before `I`, `i`, `r`, agent actions and an idle `o` use it, and kept out of jj
  snapshots with in-tree ignore rules or the repository's local Git excludes.
  `project.deploy_config_skill = false` turns this off. Top-level
  `[[workspace_skills]]` entries deploy additional skill directories into
  `.agents/skills/` or `.claude/skills/` once the bookmark ignores them. Existing
  copies are kept; previews and dry runs list the destinations. See
  [workspace skills](docs/configuration.md#workspace-skills).

### Changed

- **Breaking for projects that set `[security] level`:** network and VCS flags
  come only from the level. `--no-firewall`, `--egress`, `--extra-domain`,
  `--allow-github`, `--vcs-access`, `--pi-ollama` and proxy or CA flags in
  `sandbox.extra_args`, profile or custom arguments are refused before launch
  instead of appended, `network.no_firewall` is ignored, and
  `network.internet_proxy`, `ca_certs`, the build-proxy settings and
  `security.egress` must be set in the global config. Projects without
  `[security]` keep their launcher commands.
- **Breaking:** commit summaries now run the commit-reviewer persona (Codex
  `gpt-6-luna`, low effort by default) pinned at API-only egress, whatever the
  network settings: the default `security.egress = "sidecar"` needs the egress
  sidecar set up with `project-sandbox-egress`, or set `security.egress =
  "firewall"` in the global config. Shared `--extra-domain`, `--allow-github`
  and `--no-firewall` no longer reach them; corporate proxy and CA settings do.
- Without profiles or a remembered choice, launch forms start in persona mode
  with persona implementer on the default provider instead of custom settings.
  The form's **profile** field is now **setup**.
- The project's example workflow drops the `spec-commits` step and its
  `commits` result key, since jj keeps each step's work in distinct changes, and
  its actions name personas.
- **BREAKING (agent gateway):** `network.agent_proxy` is used only by launches
  that opt in with `gateway = true` (profiles, the launch form or
  `defaults.gateway`), and only for `pi`, `opencode` and `bash`. Claude and Codex
  launches no longer receive `--agent-proxy`, which made them fail. Gateway
  launches always pass `--model` (including bash), and OpenCode models get the
  `agent-proxy/` prefix. Add `gateway = true` to profiles that used the gateway.
  See [agent gateway](docs/configuration.md#agent-gateway).
- Unknown keys in the project config are ignored with a warning; sbx-tui lists
  them and asks for confirmation before opening the TUI. Unknown global keys
  and invalid values remain errors.
- **Config validation:** agent names (`defaults`, profiles, actions, `[models]`)
  and `sandbox.runtime` are checked for form, not against a fixed list, so
  `copilot`, `colima` and `chroot` load. `sbx-tui doctor` reports unsupported
  values.
- New workspaces are created before sandbox launches with
  `jj workspace add --no-colocate` and registered under their directory name, as
  project-sandbox does, including for slash-named bookmarks. A sandbox start
  reports a workspace registered under another name instead of reusing it.
- Workspace cleanup protects the directory holding the jj repository store,
  verifies that a directory is still the selected workspace before deleting it,
  holds the job and task locks through deletion, and deletes a bookmark only
  when it was selected and is still merged.
- `--init` installs guidance under a per-workspace lock and stops at symlinked
  guidance paths instead of writing through them.
- `scripts/make-release.sh` runs one release per checkout at a time and requires
  a jj working copy with a single parent.

### Fixed

- Editing a queued prompt preserves its saved launch settings and security level.
  Feedback-triggered successor actions honor their configured profile, persona and level.
- Bookmark operations use the recorded commit even when another bookmark has the
  same name as its hash. Workspace discovery, cleanup and conflict listings preserve
  spaces and line breaks in paths.
- Sandbox launches reject arguments that redirect a workspace outside its
  reservation. Dry-run launches preview host-side bookmark preparation, and a
  shared `--dry-run` leaves pending queue entries available for a live run.
- Config edits preserve file permissions. A stale trust prompt cannot replace
  a newer approval. Workspace cleanup requires a fresh selection when the files
  at risk change after review.
- Concurrent TUIs and `sbx-tui config` edits no longer overwrite each other's
  launch defaults, host commands, or config and profile changes.
- Durable state files also sync their directory after replacement, so a completed
  write survives a crash.
- The TUI reads the live terminal size at startup and on resize, so exported
  `COLUMNS` / `LINES` no longer override it, and repaints fully when a
  multiplexer client reattaches.
- Missing state directory ancestors such as `$XDG_STATE_HOME` are created
  owner-only; project-sandbox refuses private storage under a group- or
  world-writable ancestor.
- `scripts/e2e-test.sh` honors quoted `--command` values and failing version
  probes, and the source distribution includes the smoke-test prerequisites.

## [0.2.0] - 2026-11-16

### Added

- `:doctor` explains unavailable comparisons to main, including missing or
  conflicted bookmarks and the failing jj command's output. The CLI doctor also
  checks comparisons. Queue dispatch refreshes retain comparison values.
- Persistent per-bookmark queues for unsupervised prompts and configured agent
  actions. Busy bookmarks accept more prompts, executed in order when free.
  `L` opens the queue with Vim navigation, selection, editing, reordering,
  undo/redo and named marks; `p` pauses or resumes dispatch for that bookmark.
  Pending tasks resume when sbx-tui reopens; interactive sessions remain manual.
- Individual JSON records for queued tasks, retained after completion with status,
  logs and pinned commit links. In `L`, Enter opens a started task's log, `P` shows
  details, `c` reviews its commits and `dd` deletes a finished task.

### Changed

- Operation history opens with `O`; `L` opens the prompt queue.
- Editing the prompt queue automatically pauses dispatch for that bookmark;
  press `p` to resume after editing or cancelling the form.
- Every background prompt run appears in the task list, including immediate
  launches and dry-run previews.

## [0.1.3] - 2026-11-12

### Added

- Named agent profiles for interactive and background launches, with agent,
  model, effort, fast mode and extra project-sandbox arguments. Use
  `:config-profiles` to create or edit profiles in the project config; launch
  forms remember the last successfully used profile per repository and offer
  **custom** for individual settings. See
  [agent profiles](docs/configuration.md#agent-profiles).
- Diff review remembers the current commit and selected file row when returning
  to the bookmark list during the current TUI session. Direct comparisons also
  remember their selected row; reviews fall back to the first commit if the
  saved commit is no longer present.

### Changed

- Moving the working copy with `@` skips creating a `saved/…` bookmark when the
  previous change is already an ancestor of main. This respects the configured
  main bookmark or detects `main`, `master` or `trunk`; unbookmarked work is
  still saved when main is missing or conflicted.
- The release script keeps verified artifacts in `dist/` and removes completed
  release state after PyPI publication, while retaining unfinished releases.

### Fixed

- The bookmark table clamps horizontal scrolling when its contents shrink,
  keeping columns visible after refreshes.
- The CLI reports the installed package version instead of a hard-coded version;
  release verification now checks that it matches the release version.
- Moving the working copy correctly handles bookmark names in jj's template
  output.

## [0.1.2] - 2026-11-12

### Changed

- Seen marks are shared across bookmarks by commit ID and file change, including
  bookmarks created later. Existing saved marks are shared automatically; marking
  a file seen or unseen updates every bookmark containing that commit.
- Direct tip-to-tip comparisons share seen marks by file change across revisions,
  independently of per-commit marks and the bookmark list's reviewed count.

### Fixed

- Faster startup and bookmark refreshes: review counts read commit metadata in
  one query per distinct tip instead of generating full patches for every commit.
- Short diffs stay open in the pager, and closing the viewer returns directly
  to the file table without an Enter prompt. Diff viewers run in their own
  foreground process group; interrupting or stopping a viewer cleans up its
  processes and restores the terminal before resuming the TUI.

## [0.1.1] - 2026-11-03

### Added

- `I` launches an interactive agent directly on the host in each selected
  workspace, or in the current checkout for `@`, creating missing workspaces as
  `o` does. Host sessions reserve their workspace like sandbox sessions, appear
  in job history and notify on completion when run in an external terminal.
  See [host agent sessions](docs/sessions.md#host-agent-sessions).
- `:host AGENT [ARGS...]` runs a chosen host agent CLI with arguments in each
  target workspace; a successful launch becomes the command for later `I`
  launches, across restarts.
- `ui.host_agent_command` customizes the default host agent command, with
  `{agent}`, `{path}` and `{branch}` placeholders.
- Diff review (`=`) on a single bookmark or `@` now reviews each commit in
  `main..bookmark` separately, oldest first; `[` and `]` move between commits.
  Selecting two revisions keeps the direct tip-to-tip comparison.

### Changed

- `@ working copy` is no longer protected: `i`, `r` and configured agent actions
  run directly in the current checkout, including its local skills and other
  ignored files.
- Seen marks are stored per bookmark, commit and file change. The `reviewed`
  column counts file changes in commits outside main, so a file changed in two
  commits counts twice. Rewriting a commit makes its files unseen again.
- `host` is a reserved command name and cannot be used for a configured command.
- The README installs from PyPI by default.

## [0.1.0] - 2026-11-01

Initial release.

### Added

- vim/ranger-style terminal UI for running coding agents in
  [project-sandbox](https://github.com/pkrusche/project-sandbox) containers,
  with one sandbox and jj workspace per bookmark.
- Interactive sessions (`i`) and unsupervised background runs (`r`) with
  prompts, optional timeouts, model and effort selection, and completion
  notifications.
- Configurable terminals for interactive sessions: inline, tmux, zellij,
  screen or a custom command.
- Agent-assisted octopus merge and rebase of selected bookmarks.
- Bookmark history graph, op log, delete (`dd`) and undo (`u`).
- Diff review against main with per-file seen marks and a `reviewed` column.
- Command line with shell commands (`:!cmd`), configured commands, background
  tasks in the repository (`:&`) or in each selected workspace (`:*`),
  `[actions]` agent prompts and leader-key mappings.
- Workspace cleanup and a default `:abandon-empty` command.
- `sbx-tui --init` project detection and a local configuration skill,
  `sbx-tui config`, `sbx-tui doctor` and `--update-models`.
- Project config is only loaded after review.

[Unreleased]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.1.3...v0.2.0
[0.1.3]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/pkrusche/project-sandbox-tui/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/pkrusche/project-sandbox-tui/releases/tag/v0.1.0
