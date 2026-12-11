# Sessions

## One sandbox per bookmark

Bookmark sessions use separate jj workspaces.
A workspace is busy while any TUI instance or project-sandbox session uses it,
including sessions started from a shell.
The bookmark is reserved as soon as the launcher accepts the session,
including during image preparation. The list and run detail show the
`preparing`, `stopping` and `finalizing` phases when the launcher reports them.

`o`, `I`, `i`, `r` and agent actions create a missing workspace at
project-sandbox's location before starting, on a new change on top of the
bookmark (`jj workspace add --no-colocate`). It is registered under its directory
name (`feature-x-1a2b3c` for `feature/x`), as project-sandbox does, so later
sessions reuse it with `keep_workspace` and teardown can remove it. A sandbox
start refuses a workspace registered under another name by an older version:
rename it with `jj workspace rename` inside it, or remove it with `W`. Rows with
a starting session wait for the session's own workspace. Before starting, the
bundled `sbx-tui-config` and `sbx-tui-safety` skills and any configured
[workspace skills](configuration.md#workspace-skills) are copied in.
Sandbox launches, host agents and per-workspace host tasks verify the jj
registration before reusing an existing directory. Editors can open an
unregistered path for inspection after showing the issue.

Select `@ working copy` to run directly in the TUI's checkout with `i`, `r`, or
a configured agent action. These sessions use the existing files, including
project-local skills and other ignored files that a new jj workspace would not
contain. They omit `--branch` and the workspace options, and share the same
busy-session checks as bookmark sessions.

The main bookmark is greyed out and protected from sessions, including
interactive runs, background runs and configured agent actions. Press `n` to
create a bookmark for changes, then start a session there. Main follows
`project.main_branch`, or the first existing bookmark main/master/trunk.

Background jobs survive quitting; restarting re-adopts them and announces any
that finished. Quitting (`q` or `ctrl+q`) while jobs or sessions are running
asks for confirmation; `y` quits, and `ctrl+q` again over the dialog also quits.

`x` cancels an unsupervised run in three steps, one per press:

1. SIGINT to the launcher process only, so project-sandbox can commit work and
   close its session. A wrapper in `sandbox.command`, such as `uv run`, must
   forward it.
2. SIGTERM to the launcher's process group, if the run is still going.
3. SIGKILL and `project-sandbox sessions stop` for the known session ID. If
   the launcher cannot confirm the stop, the TUI asks the runtime to stop
   the known container. The TUI forgets the record.

On a finished run, `x` clears the status at once. Presses within a second count
once. When the first press would signal several selected runs, sbx-tui lists
them and asks first. Confirmation applies to the displayed run and task IDs.
A replacement run or a newly started task needs a fresh selection. Later
presses escalate. The [bookmark history](usage.md#bookmark-history) keeps cleared runs.

Each bookmark has one current job record. When a new run replaces it or `x`
clears it, the old record moves to the bookmark's job history in the
[state directory](configuration.md#state-directory), the last 50 per
bookmark. They keep the session ID, container name, command, exit code and
end time. Launcher summaries can distinguish failure from a timeout or
interruption even when the exit codes coincide. The run detail and history
show the reported failure stage when available.

## Session findings

The finished notification and bookmark list flag config changes, capture
problems and cleanup failures. Press `P` for the run detail or `O` for older
runs. The bookmark review shows a collapsible config change block above the
diff, including any quarantined repository config and executable config keys.

When a bookmark's work was not captured, the notification names the kept
workspace. Inspect it and its repository metadata before moving the bookmark.
In a jj workspace, run `jj -R WORKSPACE status` and `jj -R WORKSPACE diff`
and review the complete set of files to keep. After resolving the capture
problem, describe the workspace change with `jj -R WORKSPACE describe`. Check
the current bookmark target and use `jj -R WORKSPACE bookmark move BOOKMARK
--to @` once you have verified that the current change is the one to publish.

## Kept workspaces

Sessions reuse a bookmark's workspace when it is kept (`keep_workspace`, or
`--keep-workspace` on the command line). Beware:

- **Later sessions add to the same change.** project-sandbox records a
  session's edits in the workspace's current change and keeps that change's
  description. When the bookmark's work is already finished and described, a
  second session's edits join that commit rather than a new one. Start a new
  change in the workspace (`jj -R <workspace> new`) before reusing it for
  unrelated work, and check `jj evolog -r <bookmark>` if a commit grew
  unexpectedly.
- **Sequential runs can still rewrite descendants.** A later edit in a kept
  ancestor workspace can rebase work created by a session that has already ended.
- **Test sessions on real bookmarks.** Trying out launch options, e.g.
  `project-sandbox --branch=<bookmark> --keep-workspace --fast`, edits that
  bookmark like any other session. Use a throwaway bookmark for experiments.
- **Sessions started from a shell are not guarded by sbx-tui.** sbx-tui blocks
  interactive launches and queues background prompts while a bookmark has a
  session, including one started from a shell once its project-sandbox session
  record exists. project-sandbox itself does
  not check sbx-tui's runs, so a session started from a shell on a bookmark that
  sbx-tui is running can share its workspace and both edit the same files.
  Check the bookmark's status column before starting one by hand.
- **Shell tasks do not wait for agents.** [`:&`](usage.md#background-commands)
  and [`:*` commands](usage.md#running-in-each-workspace) only warn when a
  session is running on the target. Tests run meanwhile may
  see half-made edits, and commands that write files change the session's work.

## Interactive sessions

`i` opens the [launch form](usage.md#launch-form). Choose a persona and provider, a saved
[agent profile](configuration.md#agent-profiles), or **custom**. Review the security
level and command preview, then press `enter`. For background prompts, use `r` and `ctrl+s` to
[run or queue](#unsupervised-task-queues).

`ui.terminal` controls where `i` opens the agent. Inline sessions suspend the TUI
until the agent exits; multiplexer modes fall back to inline outside that multiplexer.

| Mode | Agent location |
|---|---|
| `inline` (default) | Current terminal |
| `tmux` | New window named after the bookmark |
| `zellij` | New pane, closed on exit |
| `screen` | New window |
| `custom` | `ui.terminal_command`; see [command placeholders](configuration.md#settings-reference) |

Multiplexers are detected through `$TMUX`, `$ZELLIJ` and `$STY`. External sessions
show `interactive (ext)` and return immediately. For a known sandbox session,
`x` asks the launcher to stop it and reports whether the stop was confirmed or
is still in progress. Press `x` again to check progress. If the launcher cannot
confirm the stop, stop the session from its terminal. A third press forgets
the TUI record. If the stop is still not confirmed then, for example because
the agent ignores SIGTERM as an interactive `bash` does, the third press also
asks the runtime to stop the session's container. With `runtime = "colima"`,
it stops the container with the Docker CLI bound to the Colima profile's
context: the one the launcher recorded, else the one `--colima-profile` in
the launch arguments selects (`colima-project-sandbox` by default). Launches
that fail before publishing a record may stay busy for 10 minutes unless
cleared. Failed launches leave the window open until Enter.

Claude transcripts and project memory are temporary by default. Set
`sandbox.persist_agent_history = true` to keep them between sessions. A
profile can override the setting in either direction. The same saved history
is shared across the project's bookmarks and security levels. Commit review
uses temporary history.

## Host agent sessions

Press `I` to launch an interactive agent directly on the host in each selected
workspace, or in the current checkout for `@`. Missing workspaces are created
as with `o`. More than three selections ask for confirmation; inline sessions
run one after another, while external terminals open separately.

The `I` hint shows the executable that will run; `P` shows the full host command
for each selected workspace. After a successful `:host` launch, `I` reuses that
command, including its arguments, across TUI restarts. This host choice is
remembered separately from sandbox launch choices.

Until a `:host` command is remembered, the command defaults to the last-used
sandbox agent executable (or `defaults.agent`).
The agent uses its own host configuration for model, permissions and other
options. Set `ui.host_agent_command` to customize it, for example
`'my-agent --directory {path}'` or `'{agent} --model my-model'`.
`{agent}`, `{path}` and `{branch}` must each occupy a whole argument. The working
directory is always the target workspace; no path argument is appended.

Use `:host AGENT [ARGS...]` to choose an executable and pass its CLI arguments
directly, for example `:host codex --model my-model` or
`:host claude 'review the current changes'`. Shell quoting groups arguments;
shell operators and expansions are passed literally. This form uses the named
executable instead of `ui.host_agent_command` and becomes the command for future
`I` launches. Failed or cancelled launches keep the previous choice.
Like `I`, it runs in each marked workspace, or the highlighted
workspace when none are marked. The `*` and `&` prefixes are not accepted.

`ui.terminal` controls where the session opens, with the same inline fallback
as `i`. For custom terminals, `{repo}` is the target workspace and `{cmd}` is
the host command. Host sessions run without project-sandbox or its container
settings. Main and targets with active agent sessions are protected.

Host sessions appear as `host agent` or `host agent (ext)` and reserve their
workspace just like sandbox sessions, including across TUI instances and
restarts. While one runs, another host or sandbox session cannot start there,
and quitting asks for confirmation. Their commands and exit status are kept in
job history. External host sessions report completion and send the usual
notifications; inline sessions return when the agent exits.

Stop a host agent in its terminal, as with other interactive sessions. `x`
clears a finished status, or forgets a stuck record after three presses without
signalling the agent. Host sessions do not capture logs or sandbox transcripts.

## Notifications and exit codes

Completion updates the row, shows a toast, rings the bell (`ui.bell`) and sends
a desktop notification via `osascript` (macOS), `notify-send` (Linux) or
`ui.notify_command`.

The launcher's recorded outcome determines the status. The exit codes below
apply when the summary has no recognized outcome.

| Exit code | Status |
|---|---|
| `0` | Completed |
| `124` | Timeout |
| `75` | Rate limited |
| `130` | Interrupted |
| Other | Failed |
| Vanished process, no summary or exit code | Orphaned |

## Unsupervised task queues

`r` accepts prompts even while a bookmark is busy. Submitting starts the task
when the bookmark is free, or appends it to that bookmark's FIFO queue. Each
entry saves its agent, model, effort, fast mode, gateway, profile or persona and
provider, security level, extra arguments, prompt and timeout. Later profile changes do not alter queued entries. Interactive
sessions (`i` and `I`) must still be started manually and are never queued.

Two fresh bookmarks on the same immutable `main` can run sessions in parallel,
including after one bookmark advances. The TUI uses jj's `immutable()` revset.
Run `jj log --count -r 'main & immutable()'` to check the base. A count of
`0` means local `main` is mutable, which can happen when it is ahead of
`main@origin`. To branch from the published commit, enter `main@origin` as
the start revision when creating each bookmark.
By default, two targets block each other if they point to the same mutable
revision or if one is a mutable ancestor of the other. This includes aliases
and the working copy. Set `protect_related_sessions = false` under `[project]`
to disable this check. Each target still admits only one active session.

Interactive and host launches show the blocking target and relationship.
Queued prompts and workflow steps wait in place and retry, including when
the relationship cannot be checked. Other eligible queues can continue.
The TUI checks its own jobs and observed launcher sessions in this repository
at reservation time. Standalone launchers do not take the TUI's lock.

The bookmark list shows the pending count and whether dispatch is paused.
Press `L` for [queue controls](usage.md#prompt-queue), logs and recorded commits.
All background prompt runs appear there, including tasks that start immediately
and dry-run previews. Pausing lets the current session finish; other bookmarks'
queues keep running.

With the default feedback settings, queued tasks start one at a time after the previous session ends, including
failed, timed-out or cancelled sessions. A launch error or a deleted/protected
bookmark pauses that queue and displays the reason; fix the issue and press
`p` to resume. Shell commands (`:&` and `:*`) retain their existing independent
behavior and are not part of the prompt queue.

Pending tasks, order, pause state, marks, and the last 100 queue edits for
undo/redo are saved in the repository's
[state directory](configuration.md#state-directory) and shared across TUI
instances. Task records retain launch settings, status, logs and pinned commit
links. Completed records
remain until explicitly deleted, independently of the bounded job history.
Undo never restores a task that has already started. Dispatch runs
while at least one sbx-tui instance is open and refreshing; the current detached
run survives quitting, and remaining tasks resume when sbx-tui reopens. Inline
interactive sessions suspend refresh until control returns to the TUI. Dry-run
mode previews submitted prompts without consuming saved queue entries or changing
their order or pause state.

## Agent-reported outcomes

Runs can publish structured progress and final success, failure, or blocked
outcomes. Process exit status remains separate. Task details retain the report
and state, and opt-in feedback policies can gate or branch the queue.
See [agent feedback](feedback.md) for reporting, interactive completion rules,
and bounded retries.
