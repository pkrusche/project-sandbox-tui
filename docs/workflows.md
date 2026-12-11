# Workflows: from interactive sessions to multi-step automation

`project-sandbox-tui` is designed to grow with how you work with coding agents.
You do not need to learn queues, feedback policies, or workflow files on day
one: start by running a single interactive sandbox session on a bookmark, then
step up to parallel background prompts and multi-step pipelines as tasks get
larger or more repeatable.

| Stage | Primary keys / commands | Best for | Human involvement |
| --- | --- | --- | --- |
| **1. Interactive** | `n`, `i`, `=` | Exploring code, clarifying requirements, pairing live with an agent | Continuous conversation in one terminal |
| **2. Unsupervised & queues** | `r`, `L`, `l`, `P`, `:action` | Well-scoped features, bug fixes, parallel work across bookmarks | Submit prompts, review logs and diffs asynchronously |
| **3. Project workflows** | `:workflow`, `L` (`i`/`o`, `p`, `enter`) | Repeatable pipelines combining planning, checks, implementation, review and host tests | Interactive planning, resolving blockers, approving review gates |
| **4. Review & integrate** | `=`, `s`, `space` + `r`, `f`, `W` | Inspecting commits, combining parallel bookmarks, landing on `main`, cleanup | Commit-by-commit review and final merge approval |

This guide follows one example Python project (`acme-api`) through all four
stages. The illustrations use the actual TUI renderer with staged project data
and sample runs.

## Before you start

From a jj repository (or a colocated Git repository after `jj git init --colocate`):

```sh
cd ~/workspace/acme-api
sbx-tui --init      # detect project type, write config, install skills & feedback guidance
sbx-tui doctor      # verify jj, project-sandbox, container runtime and providers
sbx-tui             # open the TUI
```

For a guided setup interview that configures providers, profiles and safety
settings, run `sbx-setup-wizard` first. Press `?` inside the TUI at any time
for the full key reference, or `H` to toggle the inline cheat-sheet.

---

## Stage 1: Interactive sessions (`i`)

Start with interactive sessions whenever a task is open-ended, unfamiliar, or
benefits from live back-and-forth. Each feature bookmark gets its own isolated
jj workspace and container, so the agent can edit files and run tests without
touching your main checkout or other bookmarks.

### 1. Create a feature bookmark (`n`)

The bookmark list always shows `@ working copy` at the top and `main` greyed
out at the bottom. `main` is protected from agent sessions so experiments never
land directly on your baseline.

Press `n` to create a new bookmark from `main`, for example
`feature/csv-export`, then move the cursor to it with `j` / `k`.

> **Tip:** Highlighting `@ working copy` runs directly in your current checkout
> (including local gitignored files). Use a feature bookmark whenever you want
> isolation or plan to run more than one task at a time.

### 2. Launch an interactive session (`i`)

With `feature/csv-export` highlighted, press `i` to open the launch form:

![Interactive launch form for feature/csv-export showing persona setup, Codex provider, implementer persona, security level 2, and the project-sandbox command preview.](images/workflows/01-interactive-launch.svg)

*The launch form shows the resolved model, security level flags, and the exact `project-sandbox` command before anything starts.*

The form lets you pick three things without memorizing CLI flags:

- **setup / provider / persona**: Leave **setup** on `persona` and cycle
  **provider** (`Codex`, `Claude Code`, `Gateway/Gemini`, …) and **persona**
  (`planner`, `implementer`, `debugger`, `reviewer`, …) with `h` / `l`. You can
  also switch **setup** to a saved [agent profile](configuration.md#agent-profiles)
  (`:config-profiles`) or `custom` for full manual control.
- **level**: Sets the [security level](configuration.md#security-levels) for
  this run only. Here the project default is `4` (API-only sidecar), while the
  `implementer` persona starts at `2` (firewall + package sources) so the agent
  can install Python test dependencies. Levels below the project default are
  highlighted so you always review them deliberately.
- **Command preview**: Updates live as you change fields.

Press `enter` to start. By default (`ui.terminal = "inline"`), `sbx-tui` hands
over the terminal to the sandboxed agent and returns automatically when you
exit. Inside `tmux`, `zellij`, or `screen`, set `ui.terminal` to open each
interactive session in its own window or pane while keeping the TUI visible
(see [Interactive sessions](sessions.md#interactive-sessions)).

When the session ends, `project-sandbox` captures the agent's commits onto
`feature/csv-export`. Press `=` to inspect the diff right away, or `P` to see
the run summary and exact command line.

> **Need an agent on the host instead of a container?** Press `I` (or run
> `:host AGENT [ARGS...]`) to launch an interactive host agent directly in the
> bookmark's workspace. See [Host agent sessions](sessions.md#host-agent-sessions).

---

## Stage 2: Unsupervised background runs & queues (`r`, `L`, `l`)

Once you can describe a task clearly in a prompt, you no longer need to watch
the agent work. Unsupervised runs execute in the background, capture transcripts
and structured outcomes, and let you run several independent bookmarks at the
same time.

### 1. Submit a background prompt (`r`)

Create another bookmark from `main` with `n` (for example `fix/rate-limiter`)
and press `r`. The form looks just like `i`, with **timeout** and a multi-line
**prompt** box added:

![Unsupervised launch form for fix/rate-limiter with a multi-line prompt, 1800s timeout, Codex implementer persona, and command preview.](images/workflows/02-unsupervised-launch.svg)

*Press `ctrl+s` (or click `launch`) to start the background run. `esc` keeps an edited prompt as a draft until you submit it.*

Write a concrete prompt naming the files to inspect and the verification you
expect, then press `ctrl+s`. `sbx-tui` returns to the bookmark list immediately.
Submitted prompts are saved in per-repository prompt history (`ctrl+p`/`ctrl+n`
and `ctrl+r` search inside the prompt box).

### 2. Work in parallel across bookmarks

Two fresh bookmarks can run side by side from the same immutable `main`.
If local `main` is mutable, the default `project.protect_related_sessions`
setting queues the second background prompt while both bookmarks point to that
revision. To run the example in parallel when local `main` is ahead of the
published commit, choose `main@origin` as the start revision for both bookmarks.
See [Unsupervised task queues](sessions.md#unsupervised-task-queues) for the
command to check your base and the rules for stacked bookmarks.

![Bookmark list showing chore/openapi-docs and feature/csv-export running in parallel, fix/rate-limiter completed, and 2/4 files already reviewed on feature/csv-export.](images/workflows/03-parallel-bookmarks.svg)

*One sandbox per bookmark: `feature/csv-export` is running with a follow-up queued, `chore/openapi-docs` is running concurrently, and `fix/rate-limiter` has finished (`✓`).*

The bookmark list gives you an overview at a glance:

- **Graph node**: `▶` running, `✓` completed, `✗` failed, `⏱` timeout.
- **`vs main`**: commits ahead (`↑N`), behind (`↓N`), and differing files (`ΔN`).
- **`reviewed`**: how many commit file changes you have already marked seen (`2/4`).
- **`status`**: active state, completion age, and pending queue depth (`running · 1 queued`).

Background runs keep executing even if you quit `sbx-tui` (`q`), and are
re-adopted when you reopen it. Desktop notifications and the terminal bell alert
you when a run finishes.

### 3. Queue follow-up prompts (`L`) and reuse agent actions

You do not have to wait for a running bookmark to finish before giving it the
next task. Pressing `r` on a busy bookmark appends the new prompt to its
persistent FIFO queue. Press `L` on `feature/csv-export` to inspect and manage
that bookmark's queue:

![Prompt queue for feature/csv-export showing one pending review prompt, one currently running implementation task, and one completed task with success outcome and commit ID.](images/workflows/04-prompt-queue.svg)

*Pending tasks appear in execution order above running and finished tasks. Notice that the queued review prompt uses security level `L5` (read-only VCS) while implementation uses `L2`.*

Useful queue controls in `L`:

- `n` / `r` — add another prompt to the queue (`e` edits a pending prompt).
- `J` / `K` — reorder pending tasks; `dd` deletes; `u` / `ctrl+r` undoes and redoes edits.
- `p` — pause or resume dispatch for this bookmark without stopping a running session. (Editing the queue pauses it automatically so a task does not launch mid-edit.)
- `c` — open the diff review for just the commits produced by the selected task.
- `P` — inspect the full prompt, run times, log path, and structured feedback report.

For prompts you repeat across bookmarks—like code review or running the full
check suite—save them as [`[actions]`](configuration.md#agent-actions) in
`.project-sandbox-tui.toml` and trigger them from the command line (`:review`,
`:check`) or a [leader key](usage.md#leader-key) (`\rv`, `\rc`). Actions run in
the background on the highlighted bookmark (or on every marked bookmark) and
queue automatically if a target is busy.

### 4. Inspect logs and structured outcomes (`l`, `P`)

Back on the bookmark list (or inside `L`), select a running or completed task
and press `l` (or `enter`) to open the log viewer:

![Log viewer for fix/rate-limiter showing the rendered Markdown transcript and the title bar with exit 0 and reported success.](images/workflows/05-log-feedback.svg)

*The title bar shows both the process status (`exit 0`) and the agent's structured report (`reported success (valid)`). Press `tab` to cycle through the transcript, agent event log, run feedback, and captured stdout.*

While a run is active, `l` follows new output live (`f` toggles follow, `m`
toggles Markdown rendering, `w` toggles line wrapping). Press `P` from the
bookmark list or queue to read the retained feedback summary, reported checks,
and state fields even after logs are pruned.

If a run gets stuck or heads in the wrong direction, press `x` on the bookmark
list: the first press sends `SIGINT` so `project-sandbox` can commit partial
work and close cleanly; a second press escalates to `SIGTERM`; a third stops the
container and forgets the record.

> **Want to run host tests while agents work?** See
> [Workflow: run tests while keeping sbx-tui open](command-workflow.md) for
> `:test` (foreground), `:&test` (repository background), and `:*test` (parallel
> per-workspace background tasks).

---

## Stage 3: Multi-step project workflows (`:workflow`)

For larger changes, manually chaining *plan → validate spec → implement → review
→ run host tests* gets repetitive. **Project workflows** encode that sequence
once in a shareable TOML file and let `sbx-tui` handle state handoffs,
human-in-the-loop pauses, and host verification automatically on one bookmark.

### 1. Define (or import) a workflow file

Put shareable workflows under `.project-sandbox-tui/workflows/<name>.toml` (or
import one with `sbx-tui workflow import SOURCE`). Here is a typical `spec.toml`
that starts with interactive planning, validates and implements the spec in the
background, pauses for your diff review, and finishes with a host test command:

```toml
# .project-sandbox-tui/workflows/spec.toml
[workflow]
planning_action = "plan"
first_step_interactive = true
steps = ["check", "implement", "human-review", "host:test"]
pass_state_keys = ["spec_path"]

[actions.plan]
prompt = """
Write a Markdown plan on {bookmark} with scope, acceptance criteria, and a task
checklist. Save it in the checkout and report success with state.spec_path set
to its workspace-relative path. Leave implementation for the next step.
"""
persona = "planner"

[actions.check]
prompt = """
Read previous_state.spec_path. Verify the spec is complete enough to implement.
Report blocked with the missing decisions if anything is unclear, or success if ready.
"""
persona = "checker"

[actions.implement]
prompt = """
Implement the spec at previous_state.spec_path. When a decision is needed,
record completed work and report blocked with the exact question. Report success
once tasks and targeted tests pass.
"""
persona = "implementer"

[commands]
test = "uv run pytest -q"
```

Because each action names a **persona** (`planner`, `checker`, `implementer`)
rather than a hard-coded model, and `[commands]` is defined inside the workflow
file itself, the workflow is self-contained and works for anyone on the team
regardless of which providers they use. Review and trust the file with
`sbx-tui --trust-config`.

> **Prefer a fully unattended start?** Set `first_step_interactive = false` to
> queue the planning step in the background instead of opening an interactive
> session. The planner drafts from your topic and reports `blocked` if essential
> decisions are missing.

### 2. Choose per-step providers and start (`:workflow`)

Create an idle bookmark (`n` → `feature/webhook-retries`), highlight it, and
enter:

```text
:workflow spec Add webhook retries
```

Before anything starts, `sbx-tui` opens the workflow setup dialog listing every
stage:

![Workflow stage setup dialog for spec on feature/webhook-retries showing plan (interactive), check (queued), implement (queued), human-review, and host:test with per-step setup, provider, and security level controls.](images/workflows/06-workflow-setup.svg)

*Mix providers per step—for instance Codex for planning and implementation, and Claude Code for checking the spec—while reviewing each step's security level before starting.*

Use `tab` / `j` / `k` to move between stages and `h` / `l` to adjust a step's
setup, provider, or security level. Notice that `human-review` and `host:test`
are shown right in the pipeline so you can confirm the entire plan up front.
(In `--dry-run` mode, `enter` previews every stage's resolved command and prompt
without launching anything.)

Press `enter` to begin:

1. The interactive `plan` session opens with `planning_prompt` in
   `/run/sbx-feedback/context.json`.
2. You iterate on the design together until the spec is saved at
   `docs/specs/webhook-retries.md`.
3. Ask the agent to publish its final report with
   `state.spec_path = "docs/specs/webhook-retries.md"`, then exit the session.
4. `sbx-tui` reads `state.spec_path`, copies it into `previous_state.spec_path`,
   and automatically dispatches `check`, followed by `implement`.

### 3. Resolve a `blocked` step without losing progress (`L`, `i` / `o`, `p`)

Every agent step must exit `0` and publish a valid final `success` report to
advance the workflow. If an agent hits an ambiguity—for example, whether HTTP
`429` responses should honor `Retry-After` headers over exponential backoff—it
reports `blocked` with its exact question.

`sbx-tui` pauses the bookmark's queue instead of guessing. Open `L` to see what
happened:

![Prompt queue for feature/webhook-retries paused because the implement step reported blocked, with plan and check completed above it.](images/workflows/07-workflow-blocked.svg)

*The cyan `→` in the `flow` column marks steps with later stages remaining. The queue header explains why dispatch paused.*

With the `blocked` step selected in `L`:

- Press `P` to read the full reported summary, checks, and state.
- Press `i` to inspect the blocker and open an interactive sandbox session that
  receives `blocked_guidance` (the agent's question and spec path) in its
  feedback context, **or** press `o` to read the blocker and open your editor on
  the bookmark's workspace.
- Record your decision in `docs/specs/webhook-retries.md` (or update the code).
- Return to `L` and press `p` to resume: `sbx-tui` retries the stopped
  `implement` step with its original planning context and any commits already on
  the bookmark.

If you ever want to abandon an active workflow early, select its active step in
`L` and press `X`.

### 4. Approve the `human-review` gate before `host:test` runs

Once `implement` succeeds, the workflow stops at `human-review`. `sbx-tui` never
runs a `host:` command on unreviewed agent output—even if you omit
`"human-review"` from `steps`, config loading automatically inserts one before
any `host:NAME` step.

Open `L` to see the pending review gate:

![Prompt queue for feature/webhook-retries showing awaiting review at position #1 ahead of host:test, with plan, check, and implement completed.](images/workflows/08-workflow-review-gate.svg)

*The `human-review` stage waits in the queue until every file change in the bookmark's commits outside `main` is marked seen.*

Select the `awaiting review` row and press `enter` to jump directly into the
per-commit diff review. Once you mark every file change seen (see Stage 4
below), the review stage completes and `sbx-tui` automatically checks out that
exact reviewed revision into a fresh temporary workspace, runs `uv run pytest -q`
on the host, records its output in `L` and `T`, and removes the temporary
workspace when done.

For full protocol details, queue policies (`retry_outcomes`, `on_success`,
`pass_state_keys`), and workflow rules, see [Agent run feedback](feedback.md).

---

## Stage 4: Review, integrate, and clean up (`=`, `space` + `r`, `f`, `W`)

Whether changes came from an interactive session, parallel background prompts,
or a multi-step workflow, they all finish through the same review and
integration loop.

### 1. Review commit by commit (`=`) with optional AI summaries (`s`)

Highlight any bookmark on the main list (or press `enter` on an `awaiting review`
workflow stage in `L`) and press `=` to open the per-commit diff review for
`main..bookmark`:

![Per-commit diff review for feature/webhook-retries showing commit 1/2, the bordered Commit summary panel with Complexity M and Potentially harmful N, one seen file, and a Priority badge on retry.py.](images/workflows/09-diff-review.svg)

*Press `s` to generate advisory summaries and priority file flags for all pinned commits while you browse diffs.*

Key controls in `=`:

- `[` / `]` — step to the previous or next commit.
- `enter` / `l` — view the selected file's diff in your host pager (such as `delta`); `q` returns straight to the file list.
- `=` — view all remaining unseen files in the current commit.
- `space` — toggle seen (`✓`) / unseen (`●`) on the highlighted file and move down; `A` marks the whole commit.
- `s` — ask a background reviewer agent to summarize the pinned commits, rate review complexity (`L`/`M`/`H`), flag potentially harmful changes (`Y`/`N`), and mark **Priority** files for closer inspection.

Seen marks are shared across bookmarks by commit ID and file change. If you
review `feature/csv-export` and `fix/rate-limiter` before merging them, those
marks carry over automatically into the merged bookmark.

### 2. Combine parallel bookmarks (`space` + `r`) and land on `main` (`f`)

When two or more bookmarks are ready to combine, mark them in order with `space`
(or select a range with `v`), then press `r` (background) or `i` (interactive).
The launch form switches to [merge or rebase](merging.md) mode:

- **Merge** creates a jj merge commit from the marked bookmarks and launches
  the agent to resolve conflicts and run tests. Set the result bookmark to
  `merge/csv-rate-limit` to follow this example.
- **Rebase** duplicates each input bookmark's commits onto a chosen base in
  order, leaving the original bookmarks untouched.

Back on the bookmark list, the jj graph shows how the merged bookmark joins its
parents—and your earlier seen marks carry across into the `reviewed` column:

![Bookmark list showing merge/csv-rate-limit joining feature/csv-export and fix/rate-limiter with 4/6 files already seen, feature/webhook-retries at 6/6 reviewed, and main below.](images/workflows/10-bookmark-integration.svg)

*`merge/csv-rate-limit` inherits the seen marks from its parent bookmarks (`4/6`), leaving only the remaining changes to inspect before landing.*

To finish:

1. Press `=` on `merge/csv-rate-limit` to review the remaining unseen changes.
2. Press `f` to fast-forward local `main` to the highlighted bookmark (`u` undoes
   the fast-forward if `main` has not moved since).
3. Press `W` (or run `sbx-tui --cleanup-workspaces`) to remove idle merged
   workspaces and bookmarks; see [Workspace cleanup](cleanup.md).
4. Press `O` at any time to inspect the full [op history](usage.md#op-history)
   graph of every prompt, session, merge, and rebase across the repository.

---

## Choosing the right workflow at a glance

- **Start with `i` (Interactive)** when you are still shaping the design,
  debugging something tricky, or exploring an unfamiliar part of the codebase.
- **Step up to `r` + `L` (Unsupervised & Queues)** when you have clear, bounded
  tasks—especially when you want two or three independent bookmarks making
  progress in parallel while you review earlier work.
- **Add `:action` & `\leader` shortcuts** once you find yourself typing the same
  review or verification prompts repeatedly.
- **Move to `:workflow`** when a feature benefits from a repeatable pipeline
  with structured state handoffs (`spec_path`), automatic pauses on blockers,
  and mandatory `human-review` gates before host commands execute.

## Where to go next

- [Usage and keys](usage.md) — complete keybindings, command line, diff review,
  and bookmark/op history reference.
- [Worked example: foreground and background commands](command-workflow.md) —
  running `:test`, `:&test`, and `:*test` without leaving `sbx-tui`.
- [Sessions, terminals and notifications](sessions.md) — multiplexers, kept
  workspaces, host agents, and queue details.
- [Run feedback and workflows](feedback.md) — feedback protocol, queue policies,
  blocker resolution, and workflow configuration.
- [Models, providers and personas](models.md) — how personas map to providers,
  tiers, and starting security levels.
- [Configuration](configuration.md) — profiles, security levels, agent gateway,
  and workspace skills.
