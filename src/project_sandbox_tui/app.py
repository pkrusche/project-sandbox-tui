"""The Textual application: branch list + session control."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import os
import shlex
import signal
import subprocess
import time
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from textwrap import shorten
from typing import ClassVar, cast

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, RenderResult
from rich.table import Table
from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.css.query import NoMatches
from textual.driver import Driver
from textual.drivers.linux_driver import LinuxDriver
from textual.notifications import SeverityLevel
from textual.screen import Screen
from textual.widgets import DataTable, Input, Static
from textual.widgets.data_table import ColumnKey

from project_sandbox_tui import (
    capabilities,
    catalogue,
    commands,
    commit_summary,
    doctor,
    initialization,
    launchers,
    notify,
    octopus,
    reorganise,
    security,
    terminal,
)
from project_sandbox_tui import models as models_mod
from project_sandbox_tui.cleanup import (
    Workspace,
    find_workspaces,
    force_removal_details,
    force_remove_workspace,
    remove_workspaces,
)
from project_sandbox_tui.config import (
    HOST_STEP_PREFIX,
    HUMAN_REVIEW,
    Action,
    AgentProfile,
    Config,
    ConfigError,
    ConfigScope,
    LastUsed,
    LaunchDefaults,
    ProjectTrust,
    Selection,
    StepChoice,
    Workflow,
    WorkflowTrust,
    command_warning,
    custom_providers,
    initial_choice,
    load,
    load_candidate,
    load_workflow_candidate,
    project_level,
    remember,
    resolve_launch_defaults,
    resolve_selection,
)
from project_sandbox_tui.history import PromptHistory
from project_sandbox_tui.jobs import BusyError, JobManager, JobRecord, _parse_ts
from project_sandbox_tui.opgraph import NODE, OpGraph, UndoEntry, UndoItem, draw, toposort
from project_sandbox_tui.processes import reap_later
from project_sandbox_tui.queue import (
    WORKFLOW_BUSY,
    QueuedTask,
    TaskQueue,
    WorkflowRun,
    WorkflowStep,
)
from project_sandbox_tui.review import SeenFiles, empty_review_key
from project_sandbox_tui.sandbox import (
    LaunchSpec,
    Mode,
    SessionRecord,
    agent_history_hint,
    build_argv,
    read_sessions,
    running_by_branch,
)
from project_sandbox_tui.screens.agent import AgentControls
from project_sandbox_tui.screens.command import CommandScreen
from project_sandbox_tui.screens.dialogs import (
    CleanupScreen,
    ConfirmScreen,
    DescriptionScreen,
    ForceRemove,
    HelpScreen,
    MessageScreen,
    NewBranchScreen,
    StaleWorkspaceScreen,
)
from project_sandbox_tui.screens.launch import LaunchScreen, OctopusSetup
from project_sandbox_tui.screens.log import LogScreen
from project_sandbox_tui.screens.oplog import OpLogScreen
from project_sandbox_tui.screens.profiles import ProfileEdit, ProfilesScreen
from project_sandbox_tui.screens.queue import QueueScreen
from project_sandbox_tui.screens.review import CommitReviewScreen, DiffReviewScreen, ReviewPosition
from project_sandbox_tui.screens.tasks import TasksScreen
from project_sandbox_tui.screens.workflow import Stage, WorkflowProfilesScreen
from project_sandbox_tui.settings import Editor
from project_sandbox_tui.tasks import TaskManager, TaskRecord
from project_sandbox_tui.vcs import (
    WORKING_COPY,
    Branch,
    FileChange,
    HeldByWorkspaceError,
    JjBackend,
    ReviewCommit,
    StaleWorkingCopyError,
    VcsError,
    main_branch,
    session_target_error,
    sort_branches,
    workspace_path,
)
from project_sandbox_tui.widgets import (
    GLYPHS,
    Fitted,
    KeyHints,
    PrefixKeys,
    human_age,
    modifier_key,
    restore_table_view,
)
from project_sandbox_tui.workspace_skills import (
    PreparationError,
    WorkspacePreparer,
    planned_destinations,
)

STATE_HEADING = "## Current state"  # octopus state report appended to prompts


def count_label(count: int) -> str:
    """'1 bookmark', '3 bookmarks', 'no bookmarks' (the working-copy row is not counted)."""
    if count == 0:
        return "no bookmarks"
    return f"{count} bookmark{'' if count == 1 else 's'}"


def _ts(value: str) -> float:
    return _parse_ts(value)


def _clock(timestamp: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))


HISTORY_LINES = 12  # history entries in the P pop-up
EDITOR_BATCH = 3  # o asks before opening more workspaces than this at once


@dataclass
class Row:
    branch: Branch
    job: JobRecord | None
    session: SessionRecord | None
    graph: tuple[str, int] | None = None  # history graph line and its node position
    review: tuple[int, int] | None = None  # seen/total file changes across commits outside main
    tasks: list[TaskRecord] = dataclasses.field(default_factory=list)  # host tasks, newest first
    protected: bool = False
    queued: int = 0
    queue_paused: bool = False

    def name_cell(self, selected: bool = False) -> Text:
        b = self.branch
        if selected:
            return Text(f"+ {b.label}", style="dim" if self.protected else "bold magenta")
        name = Text(b.label, style="dim" if self.protected else "bold" if b.is_current else "")
        if b.is_current:
            name.append(" ●", style="dim" if self.protected else "green")
        return name

    def status(self) -> tuple[str, str, str]:
        """(glyph, colour, status text); the P pop-up has the details."""
        job, sess = self.job, self.session
        glyph, colour, status = "", "", ""
        if job is not None:
            glyph, colour = GLYPHS.get(job.status, ("?", ""))
            if job.running:
                status = "interactive" if job.mode == "interactive" else "running"
                if job.external:
                    status = "interactive (ext)"
                if job.host:
                    status = "host agent (ext)" if job.external else "host agent"
                if job.spec.operation:  # an integration of several branches
                    verb = "merging" if job.spec.operation == "merge" else "rebasing"
                    status = verb if job.mode == "background" else f"{verb} ({status})"
                if job.phase and job.phase not in ("executing", "running"):
                    status += f" · {job.phase}"
            else:
                status = job.status.replace("_", " ")
                if job.exit_code is not None and job.status != "completed":
                    status += f" ({job.exit_code})"
                last_run = _ts(job.ended_at) or _ts(job.started_at)
                if last_run:
                    status += f" · {human_age(time.time() - last_run)} ago"
                if job.findings.note:
                    status += " · ⚠ findings"
        if sess is not None and (job is None or not job.running):
            glyph, colour = GLYPHS["external"]
            status = "busy (other)"
            if sess.phase and sess.phase not in ("executing", "running"):
                status += f" · {sess.phase}"
            if job is not None and job.findings.note:
                status += " · ⚠ findings"
        if tag := self.task_tag():
            status = f"{status} · {tag}" if status else tag
        if self.queued or self.queue_paused:
            tag = f"{self.queued} queued" + (" (paused)" if self.queue_paused else "")
            status = f"{status} · {tag}" if status else tag
        return glyph, colour, status

    def task_tag(self) -> str:
        """The latest host task, while it runs or until a newer sandbox run."""
        if not self.tasks:
            return ""
        task, job = self.tasks[0], self.job
        running = [t for t in self.tasks if t.running]
        if not running and job is not None and job.started_at > task.started_at:
            return ""
        if running:
            task = running[0]
            more = f" +{len(running) - 1}" if len(running) > 1 else ""
            return f"{task.display_name} ▶{more}"
        if task.status == "completed":
            return f"{task.display_name} ✓"
        if task.status == "failed":
            return f"{task.display_name} ✗{task.exit_code if task.exit_code is not None else ''}"
        return f"{task.display_name} {task.status}"

    def graph_cell(self) -> Text:
        """The history graph line, its node showing the run status."""
        glyph, colour, _status = self.status()
        if self.graph is None:  # the working copy is not part of the graph
            return Text(glyph or " ", style=colour)
        line, at = self.graph
        cell = Text(line[:at])
        cell.append(glyph or NODE, style=colour)
        cell.append(line[at + 1 :])
        return cell

    def cells(self, selected: bool = False) -> tuple[Text, ...]:
        b = self.branch
        _glyph, colour, status = self.status()
        return (
            self.graph_cell(),
            self.name_cell(selected),
            self.comparison_cell(),
            self.review_cell(),
            Text(b.head, style="dim"),
            Text(b.subject, overflow="ellipsis", no_wrap=True),
            Text(status, style=colour),
        )

    def review_cell(self) -> Text:
        if self.review is None:
            return Text("")
        reviewed, total = self.review
        return Text(f"{reviewed}/{total}", style="green" if reviewed == total else "dim")

    def comparison_cell(self) -> Text:
        comparison = self.branch.comparison
        if comparison is None:
            return Text("?", style="dim")
        if not (comparison.ahead or comparison.behind or comparison.changed_files):
            return Text("=", style="dim")
        marker = Text()
        for symbol, count, style in (
            ("↑", comparison.ahead, "green"),
            ("↓", comparison.behind, "yellow"),
            ("Δ", comparison.changed_files, "cyan"),
        ):
            if count:
                if marker:
                    marker.append(" ")
                marker.append(f"{symbol}{count}", style=style)
        return marker


MAIN_BINDINGS: list[BindingType] = [
    Binding("j", "app.cursor(1)", show=False),
    Binding("k", "app.cursor(-1)", show=False),
    Binding("ctrl+d", "app.page(1)", show=False),
    Binding("ctrl+u", "app.page(-1)", show=False),
    Binding("G", "app.bottom", show=False),
    Binding("g", "app.g_prefix", show=False),
    Binding("slash", "app.filter", show=False),
    Binding("v,V", "app.visual", show=False),
    Binding("space", "app.toggle_mark", show=False),
    Binding("escape", "app.clear_filter", show=False),
    Binding("i", "app.launch('interactive')", show=False),
    Binding("I", "app.open_host_agent", show=False),
    Binding("r", "app.launch('background')", show=False),
    Binding("n", "app.new_branch", show=False),
    Binding("e", "app.edit_description", show=False),
    Binding("l", "app.open_log", show=False),
    Binding("o", "app.open_editor", show=False),
    Binding("d", "app.d_prefix", show=False),
    Binding("equals_sign", "app.diff", show=False),
    Binding("u", "app.undo", show=False),
    Binding("ctrl+r", "app.redo", show=False),
    Binding("f", "app.fast_forward_main", show=False),
    Binding("at", "app.move_working_copy", show=False),
    Binding("P", "app.preview", show=False),
    Binding("O", "app.op_log", show=False),
    Binding("T", "app.tasks", show=False),
    Binding("L", "app.task_queue", show=False),
    Binding("W", "app.cleanup_workspaces", show=False),
    Binding("x", "app.cancel", show=False),
    Binding("R", "app.refresh", show=False),
    Binding("ctrl+l", "app.reload_config", show=False),
    Binding("question_mark", "app.help", show=False),
    Binding("H", "app.toggle_cheatsheet", show=False),
    Binding("colon", "app.command_line", show=False),
    Binding("q", "app.quit", show=False),
]


CHEATSHEET: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "general",
        (
            ("j k", "down / up"),
            ("gg G", "top / bottom"),
            ("^d ^u", "half page"),
            ("/", "filter"),
            (":", "command · :! :& :*"),
            ("?", "full help"),
            ("H", "hide sheet"),
            ("q", "quit"),
        ),
    ),
    (
        "sessions",
        (
            ("i", "interactive"),
            ("I", "host agent"),
            ("r", "run or queue prompt"),
            ("x", "cancel · 3×: forget"),
            ("l ⏎", "log / transcript"),
            ("P", "details / command"),
            ("O", "op history graph"),
            ("T L", "tasks / prompt queue"),
        ),
    ),
    (
        "bookmarks",
        (
            ("n e", "new / edit description"),
            ("dd", "delete bookmark"),
            ("u ^r", "undo / redo"),
            ("v V ␣", "select bookmarks"),
            ("=", "review diff"),
            ("f", "fast-forward main"),
            ("@", "working copy to bookmark"),
            ("o", "open in editor"),
            ("W", "clean workspaces"),
            ("R ^l", "refresh / reload config"),
        ),
    ),
)

FOOTER = "? full help · H keys · j/k move · i interactive · r run · q quit"
# The footer is one line: narrower terminals get fewer keys rather than lose q.
SHORT_FOOTERS = ("? full help · i interactive · r run · q quit", "? full help · q quit")
NARROW = 80  # columns; narrower terminals get shorter column headings
SUBJECT_WIDTH = 32  # Ellipsize long messages to leave room for session status,
MIN_SUBJECT = 6  # shrinking in narrow terminals rather than scrolling it away.


def _footer(*variants: str) -> Fitted:
    return Fitted(*map(KeyHints, variants))


def _cheatsheet_section(title: str, keys: tuple[tuple[str, str], ...]) -> Text:
    key_width = max(cell_len(key) for key, _what in keys) + 2
    section = Text(title, style="bold")
    for key, what in keys:
        section.append("\n")
        section.append(key + " " * (key_width - cell_len(key)), style="bold")
        section.append(what, style="dim")
    return section


class Cheatsheet:
    """The key cheat-sheet under the branch list.

    Sections sit side by side and flow onto more rows when the terminal is too
    narrow for all of them, instead of cutting their descriptions off.
    """

    GAP = 3

    def __init__(self, host_agent: str) -> None:
        self.host_agent = host_agent

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        # Each row is its own grid: a column shared between rows would be as wide
        # as its widest section, and cut off the sections beside it.
        rows: list[list[Text]] = []
        used = 0
        for title, keys in CHEATSHEET:
            keys = tuple(
                (key, f"host agent ({self.host_agent})" if key == "I" else what)
                for key, what in keys
            )
            section = _cheatsheet_section(title, keys)
            width = max(cell_len(line) for line in section.plain.splitlines())
            if rows and used + self.GAP + width <= options.max_width:
                rows[-1].append(section)
                used += self.GAP + width
            else:
                rows.append([section])
                used = width
        for index, row in enumerate(rows):
            if index:
                yield Text()  # blank line between rows of sections
            grid = Table.grid(padding=(0, self.GAP))
            for _ in row:
                grid.add_column(no_wrap=True)
            grid.add_row(*row)
            yield grid


class TtySizeDriver(LinuxDriver):
    """Use the live PTY dimensions at startup and on SIGWINCH."""

    def _get_terminal_size(self) -> tuple[int, int]:
        # Textual's default uses shutil, where exported COLUMNS/LINES take
        # precedence even after the pane has changed size.
        with contextlib.suppress(OSError):
            width, height = os.get_terminal_size(self.fileno)
            if width and height:
                return width, height
        return super()._get_terminal_size()


class MainScreen(Screen[None]):
    """Branch list. Bindings live here so they are inactive under modal forms."""

    BINDINGS: ClassVar[list[BindingType]] = MAIN_BINDINGS

    _modifier_hint = ""

    def compose(self) -> ComposeResult:
        yield Static("", id="header")
        table: DataTable[Text] = DataTable(cursor_type="row", zebra_stripes=False)
        yield table
        yield Static(self.cheatsheet(), id="cheatsheet")
        yield Input(placeholder="filter", id="filter")
        yield Static(_footer(FOOTER, *SHORT_FOOTERS), id="footer")

    def on_resize(self, event: events.Resize) -> None:
        self.update_help_layout()
        app = cast("SandboxTUI", self.app)
        if app.table.columns:  # column headings and widths depend on the width
            app._render_table()

    def cheatsheet(self) -> Cheatsheet:
        app = cast("SandboxTUI", self.app)
        try:
            agent = Path(app._host_argv(WORKING_COPY)[0]).name
        except ValueError:
            agent = "invalid command"
        return Cheatsheet(agent)

    def update_help_layout(self) -> None:
        """Collapse the sheet before it crowds out the working copy and a bookmark."""
        sheet = self.query_one("#cheatsheet", Static)
        gutter = sheet.styles.gutter
        width = max(1, self.size.width - gutter.width)
        console = self.app.console
        options = console.options.update(width=width, height=None)
        content = self.cheatsheet()
        sheet.update(KeyHints(self._modifier_hint) if self._modifier_hint else content)
        sheet_height = len(console.render_lines(content, options)) + gutter.height
        # Header, table header + working copy + bookmark + horizontal scrollbar,
        # and room for the filter even before it opens.
        app = cast("SandboxTUI", self.app)
        expanded = app.cheatsheet_visible and sheet_height + 6 <= self.size.height
        sheet.styles.height = sheet_height
        sheet.set_class(not expanded, "hidden")
        self.set_class(expanded, "with-cheatsheet")

    def on_key(self, event: events.Key) -> None:
        modifier = modifier_key(event.key)
        if not modifier:  # gg / dd only when typed in a row
            if self._modifier_hint:
                self._modifier_hint = ""
                self.query_one("#cheatsheet", Static).update(self.cheatsheet())
                self.query_one("#footer", Static).update(_footer(FOOTER, *SHORT_FOOTERS))
            app = cast("SandboxTUI", self.app)
            if app._prefix.pending:
                app._prefix.other_key(event.key)
                app._show_pending()
            if not isinstance(app.focused, Input) and app.leader_key(event):
                event.stop()  # keys after the leader trigger no bindings
                event.prevent_default()
                return
        if modifier:
            hints = {
                "ctrl": "ctrl+d/u half page down/up · ctrl+r redo · ctrl+l reload configuration",
                "shift": "G bottom · V select · P details · O op history · L queue · T tasks"
                " · R refresh · W clean up · H sheet",
            }
            hint = hints.get(modifier, f"{modifier}: no shortcuts on the bookmark list")
            self._modifier_hint = hint
            self.query_one("#cheatsheet", Static).update(KeyHints(hint))
            self.query_one("#footer", Static).update(_footer(f"? full help · {hint}", hint))
            event.stop()


def _summary_line(script: str) -> str:
    """A multi-line script's first non-empty line, marked as continuing."""
    lines = [line.strip() for line in script.splitlines() if line.strip()]
    if not lines:
        return ""
    return lines[0] + (" …" if len(lines) > 1 else "")


class SandboxTUI(App[None]):
    TITLE = "sbx-tui"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    Screen { background: $background; }
    #header { height: 1; background: $panel; padding: 0 1; }
    MainScreen DataTable { height: 1fr; border: none; scrollbar-size-vertical: 1; }
    MainScreen DataTable > .datatable--header { background: $background; color: $text-muted; }
    #filter { height: 1; border: none; padding: 0 1; display: none; }
    #filter.visible { display: block; }
    #footer { height: 1; color: $text-disabled; padding: 0 1; }
    #cheatsheet { height: auto; padding: 1 2; border-top: solid $panel; }
    #cheatsheet.hidden { display: none; }
    MainScreen.with-cheatsheet #footer { display: none; }
    """

    def __init__(
        self,
        repo: Path,
        backend: JjBackend,
        cfg: Config,
        jobs: JobManager | None = None,
        sessions_dir: Path | None = None,
        *,
        config_path: Path | None = None,
        dry_run: bool = False,
    ) -> None:
        super().__init__()
        self.repo = repo
        self.backend = backend
        self.cfg = cfg
        self.config_path = config_path
        self.dry_run = dry_run
        self.jobs = jobs or JobManager(repo, cfg)
        # What the configured launcher supports: the cached snapshot, refreshed in
        # the background after mount (capabilities.py); never probed on the UI path.
        self.capabilities = self._cached_capabilities()
        # Creates workspaces and deploys skills under the launch lock (jobs.py).
        self.workspaces = WorkspacePreparer(repo, backend)
        self.jobs.prepare = self._prepare_workspace
        self.tasks = TaskManager(self.jobs.state_dir)  # background host commands
        self.queue = TaskQueue(self.jobs.state_dir, self.tasks)
        self.sessions_dir = sessions_dir
        self.branches: list[Branch] = []
        self._reviews: dict[str, tuple[int, int]] = {}
        self._review_keys: dict[tuple[str, str], set[str]] = {}
        self._review_positions: dict[tuple[str, str, str], ReviewPosition] = {}
        self._pending_summaries: set[tuple[str, ...]] = set()
        self._commit_assessments: dict[str, commit_summary.AssessmentResult] = {}
        self.sessions: dict[str, SessionRecord] = {}
        self.filter_text = ""
        self._prefix = PrefixKeys()  # gg and dd
        self._refreshing = False
        self._refresh_again = False
        self._refreshed = asyncio.Event()  # set when the current refresh pass ends
        self._pending_select: str | None = None
        self.default_start = cfg.project.default_branch_start
        self.main = MainScreen()
        self.cheatsheet_visible = cfg.ui.cheatsheet
        self.prompt_history = PromptHistory.for_repo(repo)
        self.command_history = PromptHistory.for_repo(repo, "command_history.json")
        self._leader = commands.LeaderKeys()
        self.graph = OpGraph(self.jobs.state_dir / "opgraph.json")
        self._graph_error = ""
        self._state_errors: dict[str, str] = {}  # "jobs" / "tasks" → the error last reported
        self._listed_at = 0.0  # when the bookmarks in self.branches started being listed
        # Creating, deleting and undoing run in order: u right after n undoes n.
        self._history_lock = asyncio.Lock()
        # Branch selection for operations on several branches: space marks
        # rows (kept in marking order), v starts a visual range at the cursor.
        self.marked: list[str] = []
        self._visual_anchor: str | None = None
        self._confirming_quit = False
        self._stale_prompt = False  # the stale working copy dialog is open
        self._drafts: dict[tuple[str, ...], str] = {}  # unsent prompts, by launch target

    def notify(
        self,
        message: str,
        *,
        title: str = "",
        severity: SeverityLevel = "information",
        timeout: float | None = None,
        markup: bool = False,
    ) -> None:
        """Toasts are plain text: they quote branch names, paths and jj/tmux
        output, whose ``[`` would be read as markup. Screens' ``notify`` passes
        ``markup=True`` by default, so it is ignored here."""
        super().notify(message, title=title, severity=severity, timeout=timeout, markup=False)

    # ------------------------------------------------------------ layout

    def get_driver_class(self) -> type[Driver]:
        driver = super().get_driver_class()
        return TtySizeDriver if driver is LinuxDriver else driver

    @on(events.AppFocus)
    @on(events.Resize)
    def _repaint_terminal(self, event: events.AppFocus | events.Resize) -> None:
        # Textual redraws a changed layout. A client reattaching at the same
        # size also needs a complete frame, even if only focus changed.
        if isinstance(event, events.AppFocus) or event.size == self.size:
            self.refresh()

    @property
    def table(self) -> DataTable[Text]:
        return self.main.query_one(DataTable)

    async def on_mount(self) -> None:
        await self.push_screen(self.main)
        self.show_cheatsheet(self.cheatsheet_visible)
        table = self.table
        for label, width in (
            ("", 1),
            ("bookmark", None),
            ("vs main", None),
            ("reviewed", None),
            ("head", 8),
            ("subject", SUBJECT_WIDTH),
            ("status", None),
        ):
            table.add_column(label, width=width, key=label or "graph")
        table.focus()
        # DataTable recomputes its width on its own idle, which may come after the
        # clamp in _render_table: clamp again whenever the scrollable width changes.
        self.watch(table, "virtual_size", self._clamp_table_scroll, init=False)
        await self.refresh_data()
        self._refresh_timer = self.set_interval(self.cfg.ui.refresh_seconds, self.refresh_data)
        if not self._review_project_config():  # a review reloads and notifies afterwards
            self._notify_config_warnings()
        self._refresh_capabilities()

    async def on_unmount(self) -> None:
        workers = [worker for worker in self.workers if worker.group == "commit-summary"]
        for worker in workers:
            if not worker.is_cancelled:
                worker.cancel()
        await asyncio.gather(*(worker.wait() for worker in workers), return_exceptions=True)

    # ------------------------------------------------------------ data

    @property
    def worktree_dir(self) -> Path | None:
        wd = self.cfg.project.worktree_dir
        return self.cfg.resolve_path(wd, self.repo) if wd else None

    async def refresh_data(self) -> None:
        if self._refreshing:
            # Coalesce: rerun once the current pass ends, and wait for that rerun
            # so callers see data at least as fresh as their own changes.
            self._refresh_again = True
            await self._refreshed.wait()
            return
        self._refreshing = True
        self._refreshed = asyncio.Event()
        try:
            await self._refresh_once()
            while self._refresh_again:
                self._refresh_again = False
                await self._refresh_once()
        finally:
            self._refreshing = False
            self._refreshed.set()

    async def _refresh_once(self) -> None:
        listed_at = time.time()
        listed = True
        try:
            branches = await asyncio.to_thread(
                self.backend.list_branches, compare_to_main=self.cfg.project.main_branch
            )
        except StaleWorkingCopyError:
            self._prompt_stale()
            branches = self.branches
            listed = False
        except VcsError as exc:
            self.notify(str(exc), severity="error", timeout=8)
            branches = self.branches
            listed = False
        self.branches = sort_branches(branches)
        if listed:  # first: sessions and jobs are read back to back, then redrawn
            self._listed_at = listed_at
            await self._sync_graph(listed_at)
            self._reviews = await asyncio.to_thread(self._review_counts)
        records = await asyncio.to_thread(read_sessions, self.sessions_dir)
        self.sessions = running_by_branch(
            records, self.repo, [b.name for b in self.branches], self.worktree_dir
        )
        # A full disk or read-only state directory must not crash the TUI (and
        # with it every refresh after a restart): report it and keep going.
        try:
            # In a thread: another instance's cleanup or undo may hold the jobs lock.
            for job in await asyncio.to_thread(self.jobs.refresh, self.sessions, records=records):
                self._announce(job)
        except OSError as exc:
            self._state_problem("jobs", f"could not update the run records: {exc}")
        else:
            self._state_problem("jobs", "")
        try:
            for task in await asyncio.to_thread(self.tasks.refresh):
                self._announce_task(task)
        except OSError as exc:
            self._state_problem("tasks", f"could not update the task records: {exc}")
        else:
            self._state_problem("tasks", "")
        try:
            await asyncio.to_thread(self.queue.refresh, self.jobs, self._task_outcome)
            if (
                listed
                and not self._sandbox_dry_run()
                and any(
                    not q.paused and (q.tasks or q.needs_decision(self.cfg.feedback))
                    for q in self.queue.queues.values()
                )
            ):
                # Finalise the previous run against a fresh bookmark snapshot
                # before a queued launch replaces its job record.
                listed_at = time.time()
                self.branches = sort_branches(
                    await asyncio.to_thread(
                        self.backend.list_branches, compare_to_main=self.cfg.project.main_branch
                    )
                )
                self._listed_at = listed_at
                await self._sync_graph(listed_at)
                for job in await asyncio.to_thread(self._dispatch_queue):
                    self._record_run(job)
                    self.notify(f"{job.branch}: started queued {job.spec.label()} (pid {job.pid})")
                self._report_preparation()
            self._report_queue_errors()
        except (OSError, ValueError, VcsError) as exc:
            self._state_problem("queue", f"could not update the task queue: {exc}")
        else:
            self._state_problem("queue", "")
        # NoMatches: the app is shutting down (e.g. a worker finishing after quit)
        with contextlib.suppress(NoMatches):
            self._render_table()

    def _state_problem(self, area: str, error: str) -> None:
        """Report a state-directory error once while it lasts, not on every refresh."""
        if error and error != self._state_errors.get(area):
            self.notify(error, severity="error", timeout=8)
        if error:
            self._state_errors[area] = error
        else:
            self._state_errors.pop(area, None)

    def _review_counts(self) -> dict[str, tuple[int, int]]:
        """Count seen files across commits, caching identities until either tip changes."""
        marks = SeenFiles.for_repo(self.repo).seen()
        main = self.main_name()
        base = next((b.commit for b in self.branches if b.name == main), "")
        counts: dict[str, tuple[int, int]] = {}
        keys: dict[tuple[str, str], set[str]] = {}
        for branch in self.branches:
            comparison = branch.comparison
            if not base or comparison is None or not comparison.ahead:
                continue
            pair = (base, branch.commit)
            current = keys.get(pair, self._review_keys.get(pair))
            if current is None:
                try:
                    current = self.backend.review_file_keys(*pair)
                except VcsError:
                    continue  # retry on refresh; don't show a stale reviewed count
            keys[pair] = current
            if current:
                counts[branch.name] = (len(marks & current), len(current))
        self._review_keys = keys
        return counts

    def _prompt_stale(self) -> None:
        """Ask once, while it lasts, whether to update the stale working copy or exit."""
        if self._stale_prompt:
            return
        self._stale_prompt = True

        def decided(update: bool | None) -> None:
            if update:
                self.run_worker(self._update_stale(), group="stale", exclusive=True)
            else:
                self._stale_prompt = False
                self.exit()

        self.push_screen(StaleWorkspaceScreen(str(self.repo)), decided)

    async def _update_stale(self) -> None:
        try:
            await asyncio.to_thread(self.backend.update_stale)
        except VcsError as exc:
            self.notify(f"could not update the working copy: {exc}", severity="error", timeout=8)
        else:
            self.notify("updated the stale working copy")
        # Reopens the dialog if it is still stale.
        self._stale_prompt = False
        await self.refresh_data()

    async def _sync_graph(self, listed_at: float) -> None:
        """Adopt bookmarks created elsewhere and record finished runs."""
        try:
            await asyncio.to_thread(
                self.graph.sync,
                self.branches,
                dict(self.jobs.jobs),  # a snapshot: launches add to the dict meanwhile
                listed_at,
                self.backend.bookmarked_ancestors,
                self.main_name() or "",
            )
        except OSError as exc:
            error = f"could not save the bookmark history: {exc}"
            if error != self._graph_error:  # once, not on every refresh
                self.notify(error, severity="error", timeout=8)
            self._graph_error = error
        else:
            self._graph_error = ""

    def _announce(self, job: JobRecord) -> None:
        if not self.jobs.mark_notified(job):
            return
        title = f"sbx-tui: {job.branch} {job.status.replace('_', ' ')}"
        detail = job.spec.label()
        if job.exit_code is not None:
            detail += f" · exit {job.exit_code}"
        if job.feedback_path:
            detail += f" · {job.feedback_detail()}"
        if job.failure_stage:
            detail += f" · failed during {job.failure_stage}"
        if job.findings.note:
            detail += f" · {job.findings.note}"
        severity: SeverityLevel = (
            "information"
            if job.status == "completed"
            and (not job.feedback_path or job.reported_outcome == "success")
            and not job.findings.note
            else "warning"
        )
        self.notify(
            f"{job.branch}: {job.status.replace('_', ' ')} — {detail}",
            severity=severity,
            timeout=10,
            markup=False,
        )
        notify.send(title, detail, self.cfg.ui.notify_command)
        if self.cfg.ui.bell:
            self.bell()

    def _announce_task(self, task: TaskRecord) -> None:
        if task.workflow_repo or not self.tasks.mark_notified(task):
            return
        status = task.status
        if task.exit_code is not None and status != "completed":
            status += f" ({task.exit_code})"
        self.notify(
            f"{task.bookmark}: {task.display_line} {status}",
            severity="information" if task.status == "completed" else "warning",
            timeout=10,
        )
        title = f"sbx-tui: {task.bookmark} {task.display_name} {status}"
        notify.send(title, task.line, self.cfg.ui.notify_command)
        if self.cfg.ui.bell:
            self.bell()

    def main_name(self) -> str | None:
        return main_branch(
            {b.name for b in self.branches if not b.working_copy}, self.cfg.project.main_branch
        )

    def visible_rows(self) -> list[Row]:
        """The working copy, then bookmarks in history order: children above parents."""
        needle = self.filter_text.lower()
        # Selected rows stay visible: an action must never hit a row the filter hides.
        pinned = {*self.marked, self._visual_anchor}
        shown = {
            b.name: b
            for b in self.branches
            if not needle or needle in b.name.lower() or b.name in pinned
        }
        state = self.graph.state
        bookmarks = [name for name, b in shown.items() if not b.working_copy]
        parents = state.bookmark_parents(bookmarks)
        activity = state.activity()
        recency = {n: max(float(shown[n].timestamp), activity.get(n, 0.0)) for n in bookmarks}
        order = toposort(bookmarks, parents, recency)
        lines = draw(order, parents)
        names = [name for name, b in shown.items() if b.working_copy] + order
        return [
            Row(
                shown[n],
                self.jobs.jobs.get(n),
                self.sessions.get(n),
                lines.get(n),
                self._reviews.get(n),
                self.tasks.for_bookmark(n),
                protected=bool(self._session_target_error(n)),
                queued=len(self.queue.get(n).tasks),
                queue_paused=self.queue.get(n).paused,
            )
            for n in names
        ]

    def _render_table(self) -> None:
        table = self.table
        scroll_x = table.scroll_target_x
        scroll_y = table.scroll_target_y
        selected = self._pending_select or self.selected_branch_name()
        rows = self.visible_rows()
        baseline = self.main_name()
        baseline = baseline or self.cfg.project.main_branch or "main"
        narrow = self.main.size.width < NARROW
        comparison_col = table.columns[ColumnKey("vs main")]
        comparison_col.label = Text(baseline if narrow else f"vs {baseline}")
        # Measured here, not as rows arrive: rows already drawn keep the old width.
        comparison_col.content_width = max(
            [cell_len(comparison_col.label.plain), *(r.comparison_cell().cell_len for r in rows)]
        )
        review_col = table.columns[ColumnKey("reviewed")]
        review_col.label = Text("seen" if narrow else "reviewed")
        review_col.content_width = max(
            [review_col.label.cell_len, *(r.review_cell().cell_len for r in rows)]
        )
        status_col = table.columns[ColumnKey("status")]
        status_col.content_width = max(
            [status_col.label.cell_len, *(cell_len(r.status()[2]) for r in rows)]
        )
        chosen = set(self.selection())  # before clear(): the visual range follows the cursor
        # Fixed width with room for the "+ " / " ●" markers, so marking a row in
        # place (update_cell) never has to widen the column.
        name_col = table.columns.get(ColumnKey("bookmark"))
        if name_col is not None:
            name_col.auto_width = False
            name_col.width = max([len("bookmark"), *(cell_len(r.branch.label) + 2 for r in rows)])
        graph_col = table.columns.get(ColumnKey("graph"))
        if graph_col is not None:  # shrinks again once wide parts of the graph are gone
            graph_col.auto_width = False
            graph_col.width = max([1, *(row.graph_cell().cell_len for row in rows)])
        subject_col = table.columns.get(ColumnKey("subject"))
        if subject_col is not None:
            subject_col.width = self._subject_width()
        table.clear()
        for row in rows:
            table.add_row(*row.cells(row.branch.name in chosen), key=row.branch.name)
        names = [r.branch.name for r in rows]
        selected_row = names.index(selected) if selected in names else None
        restore_table_view(table, scroll_x, scroll_y, selected_row)
        if selected_row is not None and selected == self._pending_select:
            self._pending_select = None
        self._render_header(chosen)

    def _clamp_table_scroll(self) -> None:
        table = self.table
        if table.scroll_target_x > table.max_scroll_x:
            table.scroll_to(x=table.max_scroll_x, animate=False, force=True)

    def _subject_width(self) -> int:
        """Up to SUBJECT_WIDTH, but narrow enough to leave room for the status."""
        table = self.table
        others = sum(
            column.get_render_width(table)
            for key, column in table.columns.items()
            if key.value != "subject"
        )
        room = self.main.size.width - 1 - others - 2 * table.cell_padding  # 1: the scrollbar
        return max(MIN_SUBJECT, min(SUBJECT_WIDTH, room))

    def _render_header(self, chosen: set[str]) -> None:
        running = self.jobs.running_count()
        jobs = self.jobs.jobs  # once: a worker's load() may swap in a new dict meanwhile
        busy_other = sum(
            1 for n in self.sessions if not ((job := jobs.get(n)) is not None and job.running)
        )
        count = sum(1 for b in self.branches if not b.working_copy)
        stats = [f"{count_label(count)} · {running} running"]
        short = [f"{count} bm · {running} run"]
        if tasks := self.tasks.running_count():
            stats.append(f"{tasks} task{'s' * (tasks != 1)}")
            short.append(f"{tasks} task{'s' * (tasks != 1)}")
        if busy_other:
            stats.append(f"{busy_other} external")
            short.append(f"{busy_other} ext")
        if self.filter_text:
            stats.append(f"filter: {self.filter_text}")
            short.append(f"/{self.filter_text}")
        if self._visual_anchor is not None:
            stats.append("VISUAL")
            short.append("VISUAL")
        if chosen:
            stats.append(f"{len(chosen)} selected")
            short.append(f"{len(chosen)} sel")
            needle = self.filter_text.lower()
            if hidden := sum(needle not in name.lower() for name in chosen):
                stats[-1] += f" ({hidden} outside the filter)"
                short[-1] += f" ({hidden} hidden)"
        pending = self._prefix.pending  # like vim's showcmd
        leader = self._leader.pending

        def header(repo: str, stats: list[str]) -> Text:
            text = Text(" sbx-tui ", style="bold reverse", no_wrap=True, overflow="ellipsis")
            if repo:
                text.append(f"  {repo}", style="bold")
            text.append(f"   {' · '.join(stats)}", style="dim")
            if pending:
                text.append(f"   {pending}…", style="bold yellow")
            if leader is not None:
                text.append(f"   {self.cfg.ui.leader}{leader}…", style="bold yellow")
            return text

        # Narrower terminals drop the repository's parent directories, then
        # abbreviate the counts, then drop the repository.
        name = self.repo.name
        variants = (
            header(str(self.repo), stats),
            header(name, stats),
            header(name, short),
            header("", short),
        )
        self.main.query_one("#header", Static).update(Fitted(*variants))

    def branch(self, name: str) -> Branch | None:
        return next((b for b in self.branches if b.name == name), None)

    def selected_branch_name(self) -> str | None:
        table = self.table
        if table.row_count == 0:
            return None
        try:
            key, _ = table.coordinate_to_cell_key(table.cursor_coordinate)
        except Exception:
            return None
        return str(key.value) if key.value is not None else None

    # ------------------------------------------------------------ selection

    def selection(self) -> list[str]:
        """Selected rows in merge / stacking order: marks in the order they were
        made, then the visual range in list order. May include the working copy;
        merges and rebases leave it out (:meth:`_launch_octopus`)."""
        names = [r.branch.name for r in self.visible_rows()]
        chosen = [n for n in self.marked]
        cursor = self.selected_branch_name()
        if self._visual_anchor in names and cursor in names:
            i, j = sorted((names.index(self._visual_anchor), names.index(cursor)))
            chosen += [n for n in names[i : j + 1] if n not in chosen]
        known = {b.name for b in self.branches}
        return [n for n in chosen if n in known]

    def _refresh_marks(self) -> None:
        """Redraw the name cells and header after the selection changed."""
        table = self.table
        chosen = set(self.selection())
        for row in self.visible_rows():
            try:
                table.update_cell(
                    row.branch.name, "bookmark", row.name_cell(row.branch.name in chosen)
                )
            except Exception:
                return  # table being rebuilt; the next render shows the marks
        self._render_header(chosen)

    def action_visual(self) -> None:
        """v / V: start a range at the cursor; press again to keep it as marks."""
        if self._visual_anchor is None:
            self._visual_anchor = self.selected_branch_name()
        else:
            self.marked = self.selection()
            self._visual_anchor = None
        self._refresh_marks()

    def action_toggle_mark(self) -> None:
        name = self.selected_branch_name()
        if name is None:
            return
        if name in self.marked:
            self.marked.remove(name)
        else:
            self.marked.append(name)
        self.action_cursor(1)  # like ranger: mark and move on
        self._refresh_marks()

    def _end_visual(self) -> None:
        """An action ends visual mode, as in vim; the range stays marked until esc."""
        if self._visual_anchor is not None:
            self.marked = self.selection()
            self._visual_anchor = None
            self._refresh_marks()

    def clear_branch_selection(self) -> bool:
        had = bool(self.marked) or self._visual_anchor is not None
        self.marked = []
        self._visual_anchor = None
        if had:
            self._refresh_marks()
        return had

    @on(DataTable.RowHighlighted)
    def _cursor_moved(self) -> None:
        if self._visual_anchor is not None:
            self._refresh_marks()

    # ------------------------------------------------------------ navigation

    def action_cursor(self, step: int) -> None:
        table = self.table
        if table.row_count:
            row = min(max(table.cursor_row + step, 0), table.row_count - 1)
            table.move_cursor(row=row, animate=False)

    def action_page(self, direction: int) -> None:
        self.action_cursor(direction * max(1, self.table.size.height // 2))

    def action_bottom(self) -> None:
        table = self.table
        if table.row_count:
            table.move_cursor(row=table.row_count - 1, animate=False)

    def action_g_prefix(self) -> None:
        if self._prefix.press("g"):
            self.table.move_cursor(row=0, animate=False)
        self._show_pending()

    def action_d_prefix(self) -> None:
        if self._prefix.press("d"):
            self.action_delete_bookmarks()
        self._show_pending()

    def _show_pending(self) -> None:
        """Show a half-typed gg / dd in the header until it completes or times out."""
        with contextlib.suppress(NoMatches):
            self._render_header(set(self.selection()))
        if self._prefix.pending:
            self.set_timer(PrefixKeys.TIMEOUT + 0.05, self._show_pending)
        elif self._leader.pending is not None:
            self.set_timer(commands.LeaderKeys.TIMEOUT + 0.05, self._show_pending)

    def action_filter(self) -> None:
        box = self.main.query_one("#filter", Input)
        box.add_class("visible")
        box.value = self.filter_text
        box.focus()

    @on(Input.Changed, "#filter")
    def _filter_changed(self, event: Input.Changed) -> None:
        self.filter_text = event.value.strip()
        self._render_table()

    @on(Input.Submitted, "#filter")
    def _filter_done(self) -> None:
        self.main.query_one("#filter", Input).remove_class("visible")
        self.table.focus()

    def action_clear_filter(self) -> None:
        box = self.main.query_one("#filter", Input)
        box.remove_class("visible")
        self.table.focus()
        if self.filter_text:
            self.filter_text = ""
            box.value = ""
            self._render_table()
        else:
            self.clear_branch_selection()  # esc also drops marks / a visual range

    @on(DataTable.RowSelected)
    def _row_selected(self) -> None:
        self.action_open_log()

    # ------------------------------------------------------------ actions

    def _sandbox_dry_run(self, extra_args: Sequence[str] = ()) -> bool:
        return self.dry_run or "--dry-run" in (*self.cfg.sandbox.extra_args, *extra_args)

    def _spec_preview(self, spec: LaunchSpec) -> str:
        paths = self.jobs.new_run_paths(spec.branch) if spec.mode == "background" else None
        if spec.mode == "background" and not spec.prompt_text.strip():
            spec = dataclasses.replace(spec, prompt_text="<prompt>")
        feedback_dir = (
            self.jobs.state_dir / "runs" / "<run-id>" if self.cfg.feedback.enabled else None
        )
        argv = build_argv(self.cfg, self.repo, spec, paths, feedback_dir, caps=self.capabilities)
        return shlex.join(argv)

    def _form_preview(self, spec: LaunchSpec) -> str:
        """Shorter preview for the launch form: state-dir paths abbreviated, then the
        skill directories the launch deploys unless the workspace has them."""
        preview = self._spec_preview(spec).replace(str(self.jobs.logs_dir), "<logs>")
        preview += "\n" + self._level_line(spec)
        if spec.agent == "claude":
            preview += "\n" + agent_history_hint(self.cfg, spec, self.capabilities)
        targets = planned_destinations(self.cfg, self.repo, spec.branch)
        if targets:
            preview += "\nskills (if missing): " + ", ".join(map(str, targets))
        return preview

    def _require_branch(self) -> str | None:
        name = self.selected_branch_name()
        if name is None:
            self.notify("no bookmark or working copy selected", severity="warning")
        return name

    def _action_branches(self) -> list[str]:
        """Use the selection when present, otherwise the highlighted row."""
        self._end_visual()
        chosen = self.selection()
        if chosen:
            return chosen
        name = self._require_branch()
        return [name] if name is not None else []

    def action_fast_forward_main(self) -> None:
        chosen = self._action_branches()
        if not chosen:
            return
        if len(chosen) != 1:
            self.notify("select one target to fast-forward main", severity="warning")
            return
        target = chosen[0]
        branch = self.branch(target)
        if branch is None:
            self.notify("select a target to fast-forward main", severity="warning")
            return
        main = self.main_name()
        if main is None:
            self.notify("no main bookmark found; configure project.main_branch", severity="warning")
            return
        self._fast_forward_main(main, target)

    def action_move_working_copy(self) -> None:
        chosen = self._action_branches()
        if not chosen:
            return
        if len(chosen) != 1:
            self.notify("select one bookmark for the working copy", severity="warning")
            return
        target = chosen[0]
        branch = self.branch(target)
        if branch is None or branch.working_copy:
            self.notify("select a bookmark for the working copy", severity="warning")
            return
        self._confirm_running_tasks(
            [WORKING_COPY],
            f"move the working copy onto {target}?",
            "Checking out the bookmark changes the repository's files under these tasks.",
            "move",
            lambda: self._move_working_copy(target),
        )

    @work(group="vcs")  # not exclusive: see _create_branch
    async def _move_working_copy(self, target: str, new_in_holders: bool = False) -> None:
        """``new_in_holders``: the user agreed to start new changes in workspaces holding target."""

        def move_if_idle() -> str | None:
            # Share the launch lock so another TUI cannot start a session between
            # the busy check and checkout. Read records again, not the UI cache.
            with self.jobs._locked():
                self.jobs.load()
                # A session in target's workspace would have @ moved under it.
                names = [WORKING_COPY, target] if new_in_holders else [WORKING_COPY]
                sessions = running_by_branch(
                    read_sessions(self.sessions_dir), self.repo, names, self.worktree_dir
                )
                for name in names:
                    if reason := self.jobs._busy_reason(name, sessions):
                        raise BusyError(reason)
                return self.backend.move_working_copy_to(
                    target, main=self.cfg.project.main_branch, new_in_holders=new_in_holders
                )

        try:
            async with self._history_lock:
                saved = await asyncio.to_thread(move_if_idle)
        except HeldByWorkspaceError as exc:
            self._confirm_new_in_holders(exc)
        except (BusyError, VcsError) as exc:
            self.notify(str(exc), severity="error", timeout=8)
        else:
            message = f"working copy moved onto {target}"
            if new_in_holders:
                message += "; workspace started a new change"
            if saved:
                message += f"; previous change saved as {saved}"
            self.notify(message)
        await self.refresh_data()

    def _confirm_new_in_holders(self, exc: HeldByWorkspaceError) -> None:
        """Offer to move a kept workspace off the commit @ is about to build on."""
        target = exc.target
        names = ", ".join(name for name, _ in exc.workspaces)

        def decided(confirmed: bool | None) -> None:
            if confirmed:
                self._move_working_copy(target, new_in_holders=True)
            else:
                self.notify(
                    f"working copy not moved; W removes workspace {names}", severity="warning"
                )

        body = (
            f"{target} is the working copy of workspace {names}, kept from an earlier "
            "session. Any later edit there, such as another session with "
            "--keep-workspace, rewrites this commit and leaves the repository's "
            "working copy stale, mixing that work into the commit you checked out.\n\n"
            f"Start a new empty change in {names} first? Its next edits then land on "
            f"top of {target}. Or cancel and remove the workspace with W."
        )
        self.push_screen(
            ConfirmScreen(f"{target} is held by a workspace", body, "new change & move"), decided
        )

    @work(group="vcs")  # not exclusive: see _create_branch
    async def _fast_forward_main(self, main: str, target: str) -> None:
        try:
            async with self._history_lock:
                moved = await asyncio.to_thread(self._fast_forward_recorded, main, target)
        except VcsError as exc:
            self.notify(str(exc), severity="error", timeout=8)
        except OSError as exc:
            self.notify(f"could not update the bookmark history: {exc}", severity="error")
        else:
            self.notify(
                f"fast-forwarded {main} to {target} (u undoes)"
                if moved
                else f"{main} already points to {target}"
            )
        await self.refresh_data()

    def _fast_forward_recorded(self, main: str, target: str) -> bool:
        """Fast-forward ``main`` and make the move undoable."""
        with self.graph.transaction() as state:
            old = self.backend._bookmark_commit(main)
            if not self.backend.fast_forward(main, target):
                return False
            new = self.backend._bookmark_commit(main)
            lineage = state.current.get(main, "")
            state.push_undo(UndoEntry("move", [UndoItem(main, lineage, old, new)]))
        return True

    def action_diff(self) -> None:
        chosen = self._action_branches()
        if not chosen:
            return
        if len(chosen) > 2:
            self.notify("select one or two revisions to diff", severity="warning")
            return
        if len(chosen) == 1:
            base = self.main_name()
            if base is None:
                self.notify(
                    "no main bookmark found; configure project.main_branch", severity="warning"
                )
                return
            target = chosen[0]
        else:
            base, target = chosen
        if len(chosen) == 1:
            self._review_commits(base, target)
        else:
            self._review_diff(base, target)

    @work(exclusive=True, group="diff")
    async def _review_commits(
        self, base: str, target: str, *, snapshot: bool = True, review_task: str = ""
    ) -> None:
        """Review files separately in each of the bookmark's pinned commits."""
        try:
            bookmark = target
            if review_task:
                target = await asyncio.to_thread(
                    self.backend._bookmark_commit, bookmark, snapshot=True
                )
                snapshot = False
            commits = await asyncio.to_thread(
                self.backend.review_commits,
                base,
                target,
                snapshot=snapshot,
            )
            changes = await asyncio.to_thread(
                lambda: [self.backend.changed_files_for_commit(commit) for commit in commits]
            )
        except VcsError as exc:
            self.notify(f"could not diff {base} and {target}: {exc}", severity="error")
            return
        job = self.jobs.jobs.get(bookmark)
        config_changes = job.findings.config_lines() if job else []
        if review_task and not any(change.files for change in changes):

            async def approve(confirmed: bool | None) -> None:
                if confirmed:
                    try:
                        seen = await asyncio.to_thread(SeenFiles.for_repo, self.repo)
                        await asyncio.to_thread(
                            seen.mark, [empty_review_key(review_task, base, target)], True
                        )
                    except OSError as exc:
                        self.notify(f"could not save review approval: {exc}", severity="error")
                        return
                    await self.refresh_data()

            self.push_screen(
                ConfirmScreen(
                    f"Review {bookmark}",
                    "\n".join(
                        [
                            *config_changes,
                            f"No changed files in {base[:12]} → {target[:12]}. Approve this step?",
                        ]
                    ),
                    "approve",
                ),
                approve,
            )
            return
        if not commits:
            if config_changes:
                self.push_screen(MessageScreen("Sandbox config changes", "\n".join(config_changes)))
            else:
                self.notify(f"no commits to review from {base} to {target}")
            return
        seen = await asyncio.to_thread(
            SeenFiles.for_repo, self.repo, review_size=sum(len(change.files) for change in changes)
        )
        title = f"{base[:12] if not snapshot else base} → {bookmark}"

        def view(commit: ReviewCommit, files: Sequence[FileChange]) -> None:
            shown = files[0].display if len(files) == 1 else f"{len(files)} files"
            paths = [path for change in files for path in change.paths]
            self._show_diff(
                f"{title}: {commit.commit[:12]}: {shown}",
                self.backend.diff_commit_files_command(commit, paths),
            )

        key = ("commits", base, bookmark)

        async def closed(position: ReviewPosition | None) -> None:
            if position is not None:
                self._review_positions[key] = position
            await self.refresh_data()

        self.push_screen(
            CommitReviewScreen(
                title,
                commits,
                changes,
                seen,
                view,
                summarize=self._summarize_commits,
                assessment=self._commit_assessment,
                position=self._review_positions.get(key),
                config_changes=config_changes,
            ),
            closed,
        )

    def _commit_assessment(
        self, commit_ids: tuple[str, ...], commit_id: str
    ) -> commit_summary.Assessment | str:
        if commit_ids in self._pending_summaries:
            return "Pending"
        result = self._commit_assessments.get(commit_id)
        if isinstance(result, commit_summary.Unavailable):
            return f"Unavailable · {result.reason}"
        return result or ""

    def _refresh_assessments(self) -> None:
        for screen in self.screen_stack:
            if isinstance(screen, CommitReviewScreen) and screen.is_mounted:
                screen.refresh_assessment()

    def _summarize_commits(self, commits: tuple[ReviewCommit, ...]) -> None:
        commit_ids = tuple(commit.commit for commit in commits)
        if commit_ids in self._pending_summaries:
            return
        try:
            cfg, spec = commit_summary.resolve_launch(self.cfg, self.repo)
        except ConfigError as exc:
            self.notify(f"Could not summarize commits. {exc}", severity="error")
            return
        if self._sandbox_dry_run():
            span = commit_ids[0][:12]
            if len(commit_ids) > 1:
                span += f" → {commit_ids[-1][:12]}"
            noun = "commit" if len(commits) == 1 else "commits"
            self.notify(
                f"Dry run · {spec.profile or f'persona {spec.persona} on {spec.provider}'}"
                f" ({spec.label()}) · {len(commits)} pinned {noun} · {span}"
            )
            return
        self._pending_summaries.add(commit_ids)
        self._refresh_assessments()
        self._run_commit_summary(cfg, spec, commits, commit_ids)

    @work(group="commit-summary")
    async def _run_commit_summary(
        self,
        cfg: Config,
        spec: LaunchSpec,
        commits: tuple[ReviewCommit, ...],
        commit_ids: tuple[str, ...],
    ) -> None:
        try:
            results = await commit_summary.run(cfg, spec, self.backend, commits)
        except (ConfigError, commit_summary.SummaryError, VcsError, OSError) as exc:
            for commit_id in commit_ids:
                if not isinstance(
                    self._commit_assessments.get(commit_id), commit_summary.Assessment
                ):
                    self._commit_assessments[commit_id] = commit_summary.Unavailable(str(exc))
            self.notify(f"No new commit assessments. {exc}", severity="error")
        else:
            self._commit_assessments.update(results)
            reasons = [
                result.reason
                for result in results.values()
                if isinstance(result, commit_summary.Unavailable)
            ]
            if reasons:
                detail = (
                    shorten(reasons[0], width=200, placeholder="…")
                    if len(set(reasons)) == 1
                    else "Open each affected commit to see its reason."
                )
                self.notify(
                    f"{len(reasons)} of {len(commit_ids)} commit assessments unavailable. {detail}",
                    severity="warning",
                )
        finally:
            self._pending_summaries.discard(commit_ids)
            if self.is_running:
                self._refresh_assessments()

    @work(exclusive=True, group="diff")
    async def _review_diff(self, base: str, target: str) -> None:
        """The changed files, to view and mark as seen one by one."""
        try:
            changes = await asyncio.to_thread(self.backend.changed_files, base, target)
        except VcsError as exc:
            self.notify(f"could not diff {base} and {target}: {exc}", severity="error")
            return
        job = self.jobs.jobs.get(target)
        config_changes = job.findings.config_lines() if job else []
        if not changes.files and not config_changes:
            self.notify(f"no differences between {base} and {target}")
            return
        seen = await asyncio.to_thread(SeenFiles.for_repo, self.repo)
        title = f"{base} → {target}"

        def view(files: Sequence[FileChange]) -> None:
            shown = files[0].display if len(files) == 1 else f"{len(files)} files"
            paths = [path for change in files for path in change.paths]
            self._show_diff(
                f"{title}: {shown}",
                self.backend.diff_files_command(changes.base, changes.target, paths),
            )

        key = ("diff", base, target)

        async def closed(position: ReviewPosition | None) -> None:
            if position is not None:
                self._review_positions[key] = position
            await self.refresh_data()

        self.push_screen(
            DiffReviewScreen(
                title,
                changes,
                seen,
                view,
                position=self._review_positions.get(key),
                config_changes=config_changes,
            ),
            closed,
        )

    def _show_diff(self, title: str, argv: list[str]) -> None:
        try:
            argv = self.backend.paged_diff_command(argv)
            with self._suspended():
                print(f"\033[2J\033[H── sbx-tui: diff {title} ──\n", flush=True)
                code = terminal.run_foreground(argv, cwd=self.backend.root)
        except (OSError, VcsError) as exc:
            self.notify(f"could not start jj diff: {exc}", severity="error")
            return
        if code not in (0, 130, -signal.SIGINT):
            self.notify(f"jj diff exited with {code}", severity="error")

    def action_launch(self, mode: Mode) -> None:
        self._end_visual()
        selected = self.selection()
        if len(selected) > 1 and WORKING_COPY in selected:
            selected = [n for n in selected if n != WORKING_COPY]
            if len(selected) > 1:
                self.notify("the working copy is left out of the merge or rebase")
        if len(selected) > 1:
            self._launch_octopus(mode, selected)
            return
        name = selected[0] if selected else self._require_branch()  # one mark wins, as for f
        if name is None:
            return
        guidance = self._blocked_guidance(name) if mode == "interactive" else ""
        self._open_launch_form(name, mode, guidance)

    def _open_launch_form(
        self, name: str, mode: Mode, blocked_guidance: str = "", *, fixed_branch: bool = False
    ) -> None:
        if reason := self._session_target_error(name):
            self.notify(reason, severity="warning")
            return
        reason = self.jobs.busy_reason(name, self.sessions)
        if reason and mode == "interactive":
            self.notify(reason, severity="warning")
            return
        last = LastUsed.load(self.repo)
        defaults = resolve_launch_defaults(self.cfg, last)
        previous = self.jobs.jobs.get(name)
        prompt = previous.spec.prompt_text if previous is not None else ""
        prompt = prompt.split(STATE_HEADING, 1)[0].rstrip()  # drop an old state report
        branch = self.branch(name)
        screen = LaunchScreen(
            name,
            mode,
            self.cfg,
            last,
            defaults,
            self._form_preview,
            prompt,
            branch_label=branch.label if branch is not None else name,
            opens_in=launchers.describe(self.cfg.ui.terminal_mode())
            if mode == "interactive"
            else "",
            prompt_history=self.prompt_history,
            branches=[name] if fixed_branch else [b.name for b in self.branches],
            draft=self._drafts.get((name,), ""),
            submit_label="run / queue" if mode == "background" else "launch",
            blocked_guidance=blocked_guidance,
            fixed_branch=fixed_branch,
        )
        known_branches = {b.name for b in self.branches}

        def chosen(spec: LaunchSpec | None) -> None:
            self._keep_draft((name,), screen.draft, spec)
            start = name if spec is not None and spec.branch not in known_branches else None
            self._launch_chosen(
                spec,
                new_branch_start=start,
                draft_key=(name,),
                blocked_guidance=blocked_guidance if spec and spec.branch == name else "",
            )

        self.push_screen(screen, chosen)

    def _open_reorganise(self, name: str = "") -> None:
        """``:reorganise [BOOKMARK]``: the unsupervised launch form, pre-filled to
        rebuild ``main..BOOKMARK`` as task-aligned commits on a new bookmark."""
        if not name:
            self._end_visual()
            selected = self.selection()
            if len(selected) > 1:
                self.notify("select one bookmark to reorganise", severity="warning")
                return
            found = selected[0] if selected else self._require_branch()
            if found is None:
                return
            name = found
        main = self.main_name()
        branch = self.branch(name)
        problem = ""
        if name == WORKING_COPY:
            problem = ":reorganise needs a bookmark, not the working copy"
        elif branch is None:
            problem = f"no bookmark {name}"
        elif main is None:
            problem = "no main bookmark to compare with (project.main_branch)"
        elif name == main:
            problem = f"select a bookmark to reorganise against {main}"
        elif branch.comparison_error:
            problem = branch.comparison_error
        elif branch.comparison is not None and not branch.comparison.ahead:
            problem = f"{name} has no commits ahead of {main} to reorganise"
        if problem or main is None:
            self.notify(problem, severity="warning")
            return
        known = {b.name for b in self.branches}
        result = reorganise.result_name(name, known)
        last = LastUsed.load(self.repo)
        draft_key = (":reorganise", name)

        screen = LaunchScreen(
            result,
            "background",
            self.cfg,
            last,
            resolve_launch_defaults(self.cfg, last),
            self._form_preview,
            branch_label=main,
            branches=[b.name for b in self.branches],
            draft=self._drafts.get(draft_key, ""),
            submit_label="run / queue",
            new_branch_only=True,
            heading=f"reorganise {main}..{name} · unsupervised run",
            render_prompt=partial(reorganise.prompt, name, main),
        )

        def chosen(spec: LaunchSpec | None) -> None:
            self._keep_draft(draft_key, screen.draft, spec, reopen=f":reorganise {name}")
            self._launch_chosen(
                spec,
                new_branch_start=main,
                draft_key=draft_key,
                remember_defaults=False,
            )

        self.push_screen(screen, chosen)

    def _blocked_guidance(self, name: str, task: QueuedTask | None = None) -> str:
        if task is None:
            queue = self.queue.get(name)
            latest = queue.predecessor
            if queue.paused and latest and latest.job and latest.job.blocked_summary:
                task = latest
        job = task.job if task else self.jobs.jobs.get(name)
        if not job or not (summary := job.blocked_summary):
            return ""
        heading = f"Blocked task on {name}"
        workflow = task.workflow if task else None
        if workflow:
            heading += f" · {workflow.name} / {workflow.action}"
        state = (job.feedback_snapshot or {}).get("state", {})
        spec_path = (workflow.state.get("spec_path") if workflow else None) or state.get(
            "spec_path"
        )
        parts = [heading]
        if isinstance(spec_path, str) and spec_path:
            parts.append(f"Spec to review · {spec_path}")
        parts.append(summary)
        return "\n\n".join(parts)

    def _resolve_blocked_task(self, task: QueuedTask, mode: str) -> None:
        name = task.branch
        guidance = self._blocked_guidance(name, task)
        if mode == "editor":
            self._open_editor_with_guidance(name, guidance)
        else:
            self._open_launch_form(name, "interactive", guidance, fixed_branch=True)

    def action_task_queue(self) -> None:
        name = self._require_branch()
        if name is None:
            return
        if reason := self._session_target_error(name):
            self.notify(reason, severity="warning")
            return
        self.push_screen(
            QueueScreen(
                self.queue,
                name,
                self._edit_queued_task,
                lambda base, tip: self._review_commits(base, tip, snapshot=False),
                self._resolve_blocked_task,
                self._review_workflow_bookmark,
            )
        )

    def _review_workflow_bookmark(self, branch: str, base: str, task_id: str) -> None:
        self._review_commits(base, branch, review_task=task_id)

    def _edit_queued_task(self, name: str, task: QueuedTask | None) -> None:
        try:
            self.queue.pause(name, True)
            if task:
                task = next((t for t in self.queue.get(name).tasks if t.id == task.id), None)
                if task is None or task.spec is None:
                    raise ValueError("task already started or was deleted")
        except (OSError, ValueError) as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"{name}: queue paused for editing; press p in the prompt queue to resume")
        last = LastUsed.load(self.repo)
        defaults = resolve_launch_defaults(self.cfg, last)
        if saved_spec := task.spec if task else None:
            # Edit the saved settings, even if the named profile has changed.
            last = LastUsed(
                agent=saved_spec.agent,
                profile="",
                extra_args=list(saved_spec.extra_args),
                model_by_agent={saved_spec.agent: saved_spec.model},
                fast_by_agent={saved_spec.agent: saved_spec.fast},
                gateway_by_agent={saved_spec.agent: saved_spec.gateway},
                providers=list(saved_spec.providers),
            )
            defaults = LaunchDefaults(
                saved_spec.agent,
                saved_spec.model,
                saved_spec.effort,
                saved_spec.timeout,
                saved_spec.fast,
                saved_spec.gateway,
            )

        def save(spec: LaunchSpec) -> str | None:
            try:
                if task and saved_spec:
                    # The editor exposes the saved launch settings as Custom. Keep their
                    # original attribution when only the prompt, timeout or level changed.
                    if (
                        not spec.profile
                        and not spec.persona
                        and spec.agent_settings() == saved_spec.agent_settings()
                    ):
                        spec.profile = saved_spec.profile
                        spec.persona = saved_spec.persona
                        spec.provider = saved_spec.provider
                    spec.operation, spec.inputs, spec.base = (
                        saved_spec.operation,
                        list(saved_spec.inputs),
                        saved_spec.base,
                    )
                    self.queue.edit(name, task.id, spec, expected=saved_spec)
                else:
                    self.queue.add(spec)
            except (OSError, ValueError) as exc:
                return str(exc)
            self.prompt_history.add(spec.prompt_text)
            return None

        screen = LaunchScreen(
            name,
            "background",
            self.cfg,
            last,
            defaults,
            self._form_preview,
            saved_spec.prompt_text if saved_spec else "",
            prompt_history=self.prompt_history,
            branches=[name],
            fixed_branch=True,
            initial_level=saved_spec.level if saved_spec else None,
            saved_spec=saved_spec,
            submit_label="save" if task else "queue",
            save=save,
        )

        def chosen(spec: LaunchSpec | None) -> None:
            if spec is not None:
                self.call_later(self.refresh_data)

        self.push_screen(screen, chosen)

    def _dispatch_queue(self) -> list[JobRecord]:
        names = [b.name for b in self.branches]

        def valid(name: str) -> str | None:
            if name not in names:
                return f"{name} no longer exists; restore it before resuming"
            return self._session_target_error(name) or None

        return self.queue.dispatch(
            self.jobs,
            lambda: self._sessions_now(names),
            valid,
            self.backend._description_commit,
            self._task_outcome,
        )

    def _task_outcome(self, task: QueuedTask) -> tuple[str, list[str]] | None:
        """Use the run's pinned outcome, never a later run's bookmark tip."""
        if task.job is None:
            return None
        node = next(
            (
                n
                for n in self.graph.state.nodes.values()
                if n.kind == "run" and (n.bookmark, n.job) == (task.branch, task.job.started_at)
            ),
            None,
        )
        result = node.commit if node and node.status and node.status != "unknown" else ""
        if not result:
            # Queue refresh holds jobs.lock. A fresh tip is safe only while
            # this is still the current run; another TUI cannot launch yet.
            current = self.jobs.jobs.get(task.branch)
            if current is None or current.queue_id != task.id or current.running:
                return None
            try:
                result = self.backend._description_commit(task.branch)
            except VcsError:
                return None  # bookmark removed; a graph outcome may arrive later
        commits = (
            [
                c.commit
                for c in self.backend.review_commits(task.base_commit, result, snapshot=False)
            ]
            if task.base_commit
            else [result]
        )
        return result, commits

    def _prepare_workspace(self, cfg: Config, spec: LaunchSpec, sandbox: bool) -> None:
        """``JobManager.prepare``: create the launch's workspace and deploy skills."""
        self.workspaces.prepare(cfg, spec.branch, sandbox=sandbox, extra_args=spec.extra_args)

    def _report_preparation(self) -> None:
        """Show what workspace preparation did or skipped (workspace_skills.py)."""
        for note in self.workspaces.take_notes():
            self.notify(
                note.message, severity="warning" if note.warning else "information", timeout=8
            )

    def _print_preparation(self) -> None:
        """Print preparation notes before a session that takes over the terminal."""
        for note in self.workspaces.take_notes():
            print(f"{'warning: ' if note.warning else ''}{note.message}", flush=True)

    def _report_queue_errors(self) -> None:
        for name, queue in self.queue.queues.items():
            previous = queue.predecessor
            hint = (
                "L then i/o on the blocked task to resolve"
                if previous and previous.job and previous.job.blocked_summary
                else "L to edit or resume"
            )
            self._state_problem(
                f"queue:{name}",
                f"{name}: queue paused: {queue.error} ({hint})" if queue.error else "",
            )

    def _launch_octopus(self, mode: Mode, chosen: list[str]) -> None:
        """r / i with bookmarks selected: merge or rebase into a new bookmark."""
        try:
            default_base = self.default_start or self.backend.default_start()
        except VcsError:
            default_base = ""
        overrides = {
            "merge": self.cfg.prompts.octopus_merge,
            "rebase": self.cfg.prompts.octopus_rebase,
        }
        setup = OctopusSetup(
            inputs=chosen,
            existing={b.name for b in self.branches if not b.working_copy},
            default_base=default_base,
            templates={
                op: overrides[op] or octopus.DEFAULT_TEMPLATES[op] for op in octopus.OPERATIONS
            },
        )
        last = LastUsed.load(self.repo)
        screen = LaunchScreen(
            "",
            mode,
            self.cfg,
            last,
            resolve_launch_defaults(self.cfg, last),
            self._form_preview,
            opens_in=launchers.describe(self.cfg.ui.terminal_mode())
            if mode == "interactive"
            else "",
            prompt_history=self.prompt_history,
            octopus=setup,
            draft=self._drafts.get(tuple(chosen), ""),
        )

        def launched(spec: LaunchSpec | None) -> None:
            self._keep_draft(tuple(chosen), screen.draft, spec)
            self._launch_chosen(spec, draft_key=tuple(chosen))

        self.push_screen(screen, launched)

    def _keep_draft(
        self,
        key: tuple[str, ...],
        draft: str | None,
        spec: LaunchSpec | None,
        reopen: str = "r",
    ) -> None:
        """Keep an edited prompt until its launch starts, so esc never loses it."""
        if draft is None:  # not an unsupervised run
            return
        if not draft:
            self._drafts.pop(key, None)
            return
        self._drafts[key] = draft
        if spec is None:
            self.notify(f"prompt kept as a draft: {reopen} brings it back")

    def _launch_chosen(
        self,
        spec: LaunchSpec | None,
        *,
        new_branch_start: str | None = None,
        draft_key: tuple[str, ...] = (),
        blocked_guidance: str = "",
        remember_defaults: bool = True,
    ) -> None:
        if spec is None:
            return
        if (spec.operation or new_branch_start is not None) and self._sandbox_dry_run(
            spec.extra_args
        ):
            if spec.operation:
                preparation = f"Would {spec.operation} {', '.join(spec.inputs)} into {spec.branch}"
                if spec.base and spec.operation == "rebase":
                    preparation += f" on {spec.base}"
            else:
                preparation = f"Would create bookmark {spec.branch} from {new_branch_start}"
            try:
                preview = self._form_preview(spec)
            except ValueError as exc:
                self.notify(str(exc), severity="error")
                return
            self.call_after_refresh(
                self.push_screen, MessageScreen("Dry run", f"{preparation}\n\n{preview}")
            )
            return
        # Start only once the form is gone and its key event is fully processed:
        # dismiss() runs this callback before the screen has been popped, and an
        # interactive session blocks the event loop until the agent exits.
        if spec.operation:
            self.clear_branch_selection()
            self.call_after_refresh(self._integrate, spec, draft_key)
            return

        self.call_after_refresh(
            self._start_launch,
            spec,
            new_branch_start=new_branch_start,
            draft_key=draft_key,
            blocked_guidance=blocked_guidance,
            remember_defaults=remember_defaults,
        )

    @work(group="octopus")  # not exclusive: see _create_branch
    async def _integrate(self, spec: LaunchSpec, draft_key: tuple[str, ...] = ()) -> None:
        """Merge / rebase the inputs into the result branch on the host, then start
        the session that resolves what is left and reviews the integration."""
        operation: octopus.Operation = "rebase" if spec.operation == "rebase" else "merge"
        plan = octopus.OctopusPlan(operation, list(spec.inputs), spec.branch, spec.base)

        def prepare() -> tuple[octopus.OctopusState, list[str]]:
            with self._creating(spec.branch, operation, spec.inputs), self.jobs._locked():
                branches = self.backend.list_branches()
                names = [b.name for b in branches]
                if reason := session_target_error(spec.branch, names, self.cfg.project.main_branch):
                    raise VcsError(reason)
                octopus.validate(plan, {b.name for b in branches if not b.working_copy})
                self.jobs.load()
                sessions = self._sessions_now([*names, spec.branch])
                if reason := self.jobs._busy_reason(spec.branch, sessions):
                    raise BusyError(reason)
                moving = [i for i in spec.inputs if self.jobs._busy_reason(i, sessions)]
                return octopus.prepare(self.repo, plan), moving

        try:
            async with self._history_lock:
                state, moving = await asyncio.to_thread(prepare)
        except (OSError, octopus.OctopusError, BusyError, VcsError) as exc:
            self.notify(f"{spec.branch}: {exc}", severity="error", timeout=10)
            await self.refresh_data()
            return
        if moving:
            self.notify(
                f"{', '.join(moving)} had a session running during the {operation}",
                severity="warning",
                timeout=8,
            )
        self.notify(
            f"{spec.branch}: {state.summary()}",
            severity="information" if state.clean else "warning",
            timeout=8,
        )
        typed = spec.prompt_text
        if spec.mode == "background":
            if spec.agent == "bash":
                spec.prompt_text = f"printf '%s\\n' {shlex.quote(state.report())}\n{typed}"
            else:
                spec.prompt_text = f"{typed.rstrip()}\n\n{state.report()}\n"
        await self.refresh_data()  # the result branch exists now
        self._start_launch(spec, history_text=typed, banner=state.report(), draft_key=draft_key)

    def _session_target_error(self, name: str) -> str:
        reason = session_target_error(
            name, [b.name for b in self.branches], self.cfg.project.main_branch
        )
        return f"{reason} (n)" if reason else ""

    def _start_launch(
        self,
        spec: LaunchSpec,
        *,
        new_branch_start: str | None = None,
        history_text: str | None = None,
        banner: str = "",
        draft_key: tuple[str, ...] = (),
        remember_defaults: bool = True,
        workflow: WorkflowRun | None = None,
        blocked_guidance: str = "",
    ) -> None:
        """Start a launch. ``remember_defaults`` False (agent actions) keeps the
        prompt history and the launch form's defaults as they are."""
        try:
            # Bookmarks and external sessions may have changed while the
            # launch form was open. Recheck immediately before starting.
            self.branches = sort_branches(self.backend.list_branches())
            if reason := self._session_target_error(spec.branch):
                raise VcsError(reason)
            if new_branch_start is not None:
                known = {b.name for b in self.branches if not b.working_copy}
                self._create_bookmark(spec.branch, new_branch_start, known)
                self.branches = sort_branches(self.backend.list_branches())
                self._pending_select = spec.branch
            if self.branch(spec.branch) is None:
                raise VcsError(f"{spec.branch} no longer exists")
            if spec.mode == "background":
                if self._sandbox_dry_run(spec.extra_args):
                    # Preview only this submission; never consume pending real tasks.
                    started = [
                        self.queue.start(
                            spec,
                            self.jobs,
                            lambda: self._sessions_now([spec.branch]),
                            lambda: self.backend._description_commit(spec.branch),
                        )
                    ]
                else:
                    self.queue.add(spec, workflow=workflow)
                    started = self._dispatch_queue()
                    self._report_queue_errors()
                for job in started:
                    self._record_run(job, history_text if job.spec == spec else None)
                    self.notify(f"{job.branch}: started {job.spec.label()} (pid {job.pid})")
                if not any(job.spec == spec for job in started):
                    self.notify(f"{spec.branch}: prompt queued (L to edit or pause)")
            elif launchers.effective_mode(self.cfg.ui.terminal_mode()) != "inline":
                self._launch_external(spec, workflow, blocked_guidance)
            else:
                self._launch_interactive(spec, banner, workflow, blocked_guidance)
        except (BusyError, ConfigError, VcsError, ValueError, launchers.LaunchError) as exc:
            self._report_preparation()
            self.notify(str(exc), severity="error", timeout=8)
        except OSError as exc:
            self._report_preparation()
            self.notify(f"could not start project-sandbox: {exc}", severity="error", timeout=8)
        else:
            self._report_preparation()
            self._drafts.pop(draft_key, None)
            if not remember_defaults:
                self.call_later(self.refresh_data)
                return
            if spec.mode == "background":
                self.prompt_history.add(spec.prompt_text if history_text is None else history_text)
                if self.queue.get(spec.branch).error:
                    self.call_later(self.refresh_data)
                    return
            # Remember accepted launches and queued prompts, but not launch errors.
            remember(
                self.repo,
                spec.agent,
                spec.model,
                spec.effort,
                spec.timeout if spec.mode == "background" else None,
                fast=spec.fast,
                gateway=spec.gateway,
                profile=spec.profile,
                extra_args=spec.extra_args,
                provider=spec.provider,
                persona=spec.persona,
                providers=spec.providers,
            )
            self.main.update_help_layout()
        self.call_later(self.refresh_data)

    @contextlib.contextmanager
    def _suspended(self) -> Generator[None, None, None]:
        """``App.suspend()`` that always resumes and keeps Ctrl+C local.

        Textual's ``suspend()`` has no try/finally around its ``yield``: an
        exception in the block (e.g. project-sandbox not on PATH) skips
        ``resume_application_mode()`` and leaves the TUI deaf to input.

        asyncio's SIGINT handler cancels the app's main task on the first
        Ctrl+C. While suspended, use ordinary KeyboardInterrupt instead so Ctrl+C
        dismisses prompts and returns to the TUI. ``terminal.run_shared`` ignores
        SIGINT while a child runs, so the caller always waits for it.
        """
        error: BaseException | None = None
        previous_sigint = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            with self.suspend():
                try:
                    yield
                except BaseException as exc:  # re-raised once the app has resumed
                    error = exc
        finally:
            signal.signal(signal.SIGINT, previous_sigint)
        if error is not None:
            raise error

    def _launch_interactive(
        self,
        spec: LaunchSpec,
        banner: str = "",
        workflow: WorkflowRun | None = None,
        blocked_guidance: str = "",
    ) -> None:
        with contextlib.ExitStack() as session:
            reservation = (
                self.queue.start_workflow(spec, workflow, self.jobs)
                if workflow
                else contextlib.nullcontext()
            )
            with reservation as task:
                job = session.enter_context(
                    self.jobs.interactive(
                        spec,
                        lambda: self._sessions_now([spec.branch]),
                        queue_id=task.id if task else "",
                        base_commit=partial(self.backend._description_commit, spec.branch)
                        if task
                        else None,
                        blocked_guidance=blocked_guidance,
                    )
                )
                if task:
                    task.job = job
            self._record_run(job)
            with self._suspended():
                print(
                    f"\n── sbx-tui: {spec.label()} on {spec.branch} ──\n{shlex.join(job.argv)}\n",
                    flush=True,
                )
                self._print_preparation()
                if workflow:
                    print(self._planning_intro(spec, workflow), flush=True)
                if blocked_guidance and job.feedback_path:
                    print(
                        "Ask the agent to read blocked_guidance in "
                        "/run/sbx-feedback/context.json.\n",
                        flush=True,
                    )
                if banner:  # e.g. what an octopus merge left to resolve; read it first
                    print(banner, flush=True)
                    with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
                        input("\n── press Enter to start the session ──")
                # The agent's `container run -it` may die with the terminal still
                # raw or non-blocking; put it back before prompting or resuming.
                try:
                    job.exit_code = terminal.run_shared(job.argv, cwd=self.repo)
                except OSError:
                    job.exit_code = 127  # like a shell: command could not be run
                    raise
                if job.exit_code:
                    with contextlib.suppress(EOFError, KeyboardInterrupt):
                        input(
                            f"\n── project-sandbox exited with {job.exit_code}; "
                            "press Enter to return to sbx-tui ──"
                        )

    @staticmethod
    def _planning_intro(spec: LaunchSpec, workflow: WorkflowRun) -> str:
        return (
            f"Workflow {workflow.name} on {spec.branch}\n"
            "Ask the planning agent to read /run/sbx-feedback/context.json and follow its "
            "planning brief. Approve the plan before asking the agent to report success, "
            "then exit the session to start the next step.\n"
        )

    def _launch_external(
        self, spec: LaunchSpec, workflow: WorkflowRun | None = None, blocked_guidance: str = ""
    ) -> None:
        """Hand the session to tmux / zellij / screen / a custom terminal command."""
        reservation = (
            self.queue.start_workflow(spec, workflow, self.jobs)
            if workflow
            else contextlib.nullcontext()
        )
        job = None
        try:
            with reservation as task:
                job = self.jobs.record_external(
                    spec,
                    None,
                    lambda: self._sessions_now([spec.branch]),
                    queue_id=task.id if task else "",
                    base_commit=partial(self.backend._description_commit, spec.branch)
                    if task
                    else None,
                    blocked_guidance=blocked_guidance,
                )
                if task:
                    task.job = job
            command = launchers.resolve_executable(job.argv)
            if workflow:
                command = launchers.host_command(
                    command, job.runner_summary_path, intro=self._planning_intro(spec, workflow)
                )
            launch = launchers.external_launch(
                self.cfg.ui.terminal_mode(),
                command,
                spec.branch,
                self.repo,
                self.cfg.ui.terminal_command,
            )
            launchers.start(launch, cwd=self.repo)
        except (OSError, launchers.LaunchError):
            if job is not None:
                if job.queue_id:
                    self.queue.discard_workflow_start(job, self.jobs)
                else:
                    self.jobs.discard(job)
            raise
        self._record_run(job)
        self.notify(f"{spec.branch}: {launch.message}", timeout=8)

    # ------------------------------------------------------------ history

    def _create_bookmark(self, name: str, start: str, known: set[str]) -> None:
        with self._creating(name, "create", [start] if start in known else None):
            self.backend.create_branch(name, start)

    @contextlib.contextmanager
    def _creating(self, name: str, kind: str, parents: list[str] | None) -> Generator[None]:
        """Keep jj creation and the corresponding undo entry under the same graph lock."""
        created = False
        try:
            with self.graph.transaction() as state:
                since = time.time()
                yield
                created = True
                branches = self.backend.list_branches()
                commit = next((b.commit for b in branches if b.name == name), "")
                if parents is None:
                    names = {b.name for b in branches if not b.working_copy}
                    main = main_branch(names, self.cfg.project.main_branch) or ""
                    parents = state.infer_parents(
                        name, commit, branches, self.backend.bookmarked_ancestors, main
                    )
                node = state.add_creation(name, kind, parents, commit, since)
                state.push_undo(UndoEntry("create", [UndoItem(name, node.id, commit)]))
        except (OSError, VcsError) as exc:
            if created:
                raise VcsError(f"created {name}, but could not record its history: {exc}") from exc
            raise

    def _record_run(self, job: JobRecord, prompt: str | None = None) -> None:
        """``prompt``: what was typed, if the run's prompt has generated parts."""
        if job.branch == WORKING_COPY:  # not a bookmark
            return
        try:
            with self.graph.transaction() as state:
                if job.queue_id and any(
                    n.kind == "run" and (n.bookmark, n.job) == (job.branch, job.started_at)
                    for n in state.nodes.values()
                ):
                    return  # retry after a queue write failed: the run is already recorded
                if job.branch not in state.current:  # created elsewhere since the last refresh
                    main = self.main_name() or ""
                    state.adopt(self.branches, self.backend.bookmarked_ancestors, main)
                state.add_run(job, prompt)
        except OSError as exc:
            self.notify(f"{job.branch}: run not recorded in the history: {exc}", severity="warning")

    def _sessions_now(self, names: list[str]) -> dict[str, SessionRecord]:
        """Sessions read again, not the UI cache, for busy checks under the jobs lock."""
        return running_by_branch(
            read_sessions(self.sessions_dir), self.repo, names, self.worktree_dir
        )

    def action_delete_bookmarks(self) -> None:
        """dd: delete the selected bookmarks, keeping their history; u restores them."""
        main = self.main_name()
        names = []
        for name in self._action_branches():
            branch = self.branch(name)
            if branch is None:
                continue
            if branch.working_copy:
                self.notify("the working copy is not a bookmark", severity="warning")
            elif name == main:
                self.notify(f"{name} is the main bookmark; not deleted", severity="warning")
            else:
                names.append(name)
        if names:
            self._confirm_running_tasks(
                names,
                f"delete {', '.join(names)}?",
                "The tasks keep running in the workspaces, which stay; "
                "the bookmarks are deleted under them.",
                "delete",
                lambda: self._delete_bookmarks(names),
            )

    def _confirm_running_tasks(
        self, names: list[str], title: str, body: str, verb: str, go: Callable[[], object]
    ) -> None:
        """Run ``go`` at once unless ``names`` have running host tasks; then ask first."""
        running = [f"{n}  {t.display_line}" for n in names for t in self.tasks.running(n)]
        if not running:
            go()
            return

        def decided(confirmed: bool | None) -> None:
            if confirmed:
                go()

        listed = "\n".join(running)
        self.push_screen(ConfirmScreen(title, f"Running tasks:\n{listed}\n\n{body}", verb), decided)

    @work(group="history")  # not exclusive: cancelling would drop what jj already did
    async def _delete_bookmarks(self, names: list[str]) -> None:
        try:
            async with self._history_lock:
                deleted, problems = await asyncio.to_thread(self._delete_idle, names)
        except OSError as exc:
            deleted, problems = [], [f"could not update the bookmark history: {exc}"]
        for problem in problems:
            self.notify(problem, severity="warning", timeout=8)
        if deleted:
            self.clear_branch_selection()
            self.notify(f"deleted {', '.join(deleted)} (u restores)")
        await self.refresh_data()

    def _delete_idle(self, names: list[str]) -> tuple[list[str], list[str]]:
        problems: list[str] = []
        items: list[UndoItem] = []
        # The jobs lock keeps other instances from starting a session meanwhile.
        with self.graph.transaction() as state, self.jobs._locked():
            self.jobs.load()
            sessions = self._sessions_now(names)
            for name in names:
                reason = self.jobs._busy_reason(name, sessions)
                if reason:
                    problems.append(f"not deleted: {reason}")
                    continue
                try:
                    commit = self.backend.delete_bookmark(name)
                except VcsError as exc:
                    problems.append(f"could not delete {name}: {exc}")
                    continue
                items.append(UndoItem(name, state.current.pop(name, ""), commit))
            if items:
                state.push_undo(UndoEntry("delete", items))
        return [item.bookmark for item in items], problems

    def action_undo(self) -> None:
        self._undo(redo=False)

    def action_redo(self) -> None:
        self._undo(redo=True)

    @work(group="history")
    async def _undo(self, redo: bool) -> None:
        try:
            async with self._history_lock:
                message, restored = await asyncio.to_thread(self._undo_step, redo)
        except (BusyError, OSError, VcsError) as exc:
            self.notify(f"{'redo' if redo else 'undo'} failed: {exc}", severity="error", timeout=8)
        else:
            self.notify(message)
            if restored:
                self._pending_select = restored
        await self.refresh_data()

    def _undo_step(self, redo: bool) -> tuple[str, str | None]:
        """Undo or redo the latest bookmark creation or deletion.

        Returns a message and a restored bookmark to select. Partial progress
        is saved after a jj failure, so retrying retains the commits already deleted.
        """
        verb = "redo" if redo else "undo"
        error: VcsError | None = None
        with self.graph.transaction() as state, self.jobs._locked():
            entry = state.redo_entry() if redo else state.undo_entry()
            if entry is None:
                return f"nothing to {verb}", None
            if entry.op == "move":  # f: put the bookmark back, unless it moved again
                for item in entry.items:
                    before, after = item.commit, item.moved_to
                    if redo:
                        self.backend.move_bookmark(item.bookmark, before, after)
                    else:
                        self.backend.move_bookmark(item.bookmark, after, before)
                state.position += 1 if redo else -1
                moved = entry.items[0].bookmark
                return f"{verb} fast-forward: moved {moved} {'forward' if redo else 'back'}", moved
            existing = {b.name: b.commit for b in self.backend.list_branches()}
            names = [item.bookmark for item in entry.items]
            if (entry.op == "create") != redo:  # remove the bookmarks again
                self.jobs.load()
                sessions = self._sessions_now(names)
                for name in names:
                    if reason := self.jobs._busy_reason(name, sessions):
                        raise BusyError(reason)
                for item in entry.items:
                    if item.bookmark in existing:
                        try:
                            item.commit = self.backend.delete_bookmark(item.bookmark)
                        except VcsError as exc:
                            error = exc
                            break
                    if state.current.get(item.bookmark) == item.lineage:
                        del state.current[item.bookmark]
                done, restored = "deleted", None
            else:
                taken = [
                    i.bookmark
                    for i in entry.items
                    if existing.get(i.bookmark, i.commit) != i.commit
                ]
                if taken:
                    raise VcsError(f"{', '.join(taken)} exists again; delete it first")
                for item in entry.items:
                    if item.bookmark not in existing:
                        try:
                            self.backend.restore_bookmark(item.bookmark, item.commit)
                        except VcsError as exc:
                            error = exc
                            break
                    if item.lineage in state.nodes:
                        state.current[item.bookmark] = item.lineage
                done, restored = "restored", names[0]
            if error is None:
                state.position += 1 if redo else -1
        if error is not None:
            raise error
        what = "creation" if entry.op == "create" else "deletion"
        return f"{verb} {what}: {done} {entry.names()}", restored

    def _history_lines(self, name: str) -> list[str]:
        state = self.graph.state
        return [
            f"{_clock(node.at)}  {state.describe(node)}"
            for node in state.history(name)[:HISTORY_LINES]
        ]

    def _job_details(self, job: JobRecord) -> list[str]:
        now = time.time()
        status = job.status.replace("_", " ")
        if job.exit_code is not None:
            status += f" (exit {job.exit_code})"
        if job.running and job.phase and job.phase not in ("executing", "running"):
            status += f" · {job.phase}"
        agent_line = f"agent       {job.spec.label()} · {job.mode}"
        if job.host:
            agent_line += " · host"
        if job.external:
            agent_line += " · external terminal"
        lines = [f"last run    {status}", agent_line]
        if job.failure_stage:
            lines.append(f"failure     {job.failure_stage}")
        lines.extend(job.findings.lines())
        started = _ts(job.started_at)
        if started:
            lines.append(f"started     {_clock(started)} ({human_age(now - started)} ago)")
        if job.ended_at:
            ended = _ts(job.ended_at)
            lines.append(f"ended       {_clock(ended)} (after {human_age(ended - started)})")
        ids = [
            f"pid {job.pid}" if job.pid > 0 else "",
            f"session {job.session_id}" if job.session_id else "",
            f"container {job.container_name}" if job.container_name else "",
        ]
        if any(ids):
            lines.append(f"ids         {' · '.join(i for i in ids if i)}")
        if job.feedback_path:
            lines += [f"run id      {job.run_id}", f"feedback    {job.feedback_detail()}"]
            if job.feedback_snapshot:
                lines.append(json.dumps(job.feedback_snapshot, indent=2))
        prompt = job.spec.prompt_text.strip().splitlines()
        if prompt:
            lines.append(f"prompt      {prompt[0]}" + (" …" if len(prompt) > 1 else ""))
        if job.log_path:
            lines.append(f"log         {job.log_path}")
        if job.argv:
            lines.append(f"command     {shlex.join(job.argv)}")
        return lines

    def action_edit_description(self) -> None:
        chosen = self._action_branches()
        if not chosen:
            return
        if len(chosen) != 1:
            self.notify("select one bookmark or working copy to describe", severity="warning")
            return
        self._edit_description(chosen[0])

    @work(group="description", exclusive=True)
    async def _edit_description(self, name: str) -> None:
        try:
            commit, description = await asyncio.to_thread(self.backend.get_description, name)
        except VcsError as exc:
            self.notify(str(exc), severity="error", timeout=8)
            return

        async def save(text: str) -> str | None:
            try:
                async with self._history_lock:
                    await asyncio.to_thread(self.backend.set_description, name, text, commit)
            except VcsError as exc:
                return str(exc)
            return None

        def finished(saved: bool | None) -> None:
            if saved:
                self.notify(f"{name}: description updated")
                self.call_later(self.refresh_data)

        self.push_screen(DescriptionScreen(name, description, save), finished)

    def action_new_branch(self) -> None:
        start = self.default_start
        if not start:
            try:
                start = self.backend.default_start()
            except VcsError:
                start = ""
        self.push_screen(NewBranchScreen(start), self._new_branch_chosen)

    def _new_branch_chosen(self, result: tuple[str, str] | None) -> None:
        self._create_branch(result)

    # Not exclusive, like the other workers that change the repository:
    # cancelling one would skip recording what jj already did. They queue on
    # _history_lock instead.
    @work(group="vcs")
    async def _create_branch(self, result: tuple[str, str] | None) -> None:
        if result is None:
            return
        name, start = result
        known = {b.name for b in self.branches if not b.working_copy}
        async with self._history_lock:
            try:
                await asyncio.to_thread(self._create_bookmark, name, start, known)
            except (OSError, VcsError) as exc:
                self.notify(str(exc), severity="error", timeout=8)
                return
        self.notify(f"created {name} at {start} (u undoes)")
        self._pending_select = name  # applied by whichever refresh sees it first
        await self.refresh_data()

    def action_open_log(self) -> None:
        chosen = self._action_branches()
        if not chosen:
            return
        if len(chosen) > 1:
            self.notify(
                "select one bookmark or working copy to view its log (esc clears the selection)",
                severity="warning",
            )
            return
        name = chosen[0]
        job = self.jobs.jobs.get(name)
        task = self.tasks.latest(name)
        if job is None and task is None:  # no log yet: history and command are next best
            self.action_preview()
            return
        if job is None or task is None:
            self.push_screen(LogScreen(*(r for r in (job, task) if r is not None)))
            return
        # Open on whichever ran last; tab switches to the other's files.
        self.push_screen(LogScreen(job, task, start=int(task.started_at > job.started_at)))

    def _task_line(self, task: TaskRecord) -> str:
        status = task.status
        if task.exit_code is not None and status != "completed":
            status += f" ({task.exit_code})"
        started = _ts(task.started_at)
        when = f"{_clock(started)}  " if started else ""
        return f"{when}{status:<16} {task.display_line}"

    def action_open_editor(self) -> None:
        chosen = self._action_branches()
        if len(chosen) == 1:
            name = chosen[0]
            self._open_editor_with_guidance(name, self._blocked_guidance(name))
            return
        if len(chosen) <= EDITOR_BATCH:
            for name in chosen:
                self._open_editor(name)
            return

        def decided(confirmed: bool | None) -> None:
            if confirmed:
                for name in chosen:
                    self._open_editor(name)

        body = "\n".join(chosen) + "\n\nEach one opens in its own editor."
        self.push_screen(ConfirmScreen(f"open {len(chosen)} workspaces?", body, "open"), decided)

    def _open_editor_with_guidance(self, name: str, guidance: str) -> None:
        if not guidance:
            self._open_editor(name)
            return

        def decided(open_editor: bool | None) -> None:
            if open_editor:
                self.call_after_refresh(self._open_editor, name)

        self.push_screen(
            ConfirmScreen(f"Resolve blocker on {name}", guidance, "open editor"), decided
        )

    def action_open_host_agent(self) -> None:
        self._open_host_agents()

    def _host_argv(self, name: str) -> list[str]:
        last = LastUsed.load(self.repo)
        if last.host_command:
            return last.host_command
        agent = resolve_launch_defaults(self.cfg, last).agent
        argv = launchers.fill_command(
            self.cfg.ui.host_agent_command or "{agent}",
            {"agent": agent, "path": str(self._workspace_dir(name)), "branch": name},
        )
        if not argv or not argv[0]:
            raise ValueError("ui.host_agent_command is empty")
        return argv

    def _remember_host_command(self, command: tuple[str, ...]) -> None:
        if command:
            with contextlib.suppress(OSError), LastUsed.edit(self.repo) as last:
                last.host_command = list(command)
            self.main.update_help_layout()

    def _open_host_agents(self, argv: tuple[str, ...] = ()) -> None:
        chosen = self._action_branches()
        if not chosen:
            return

        def go() -> None:
            for name in chosen:
                self._open_host_agent(name, argv)

        self._confirm_targets(
            chosen,
            f"open host agents in {len(chosen)} workspaces?",
            "Each opens its own host agent session." if len(chosen) > EDITOR_BATCH else "",
            "open",
            go,
        )

    def _open_host_agent(self, name: str, command: tuple[str, ...] = ()) -> None:
        """Reserve the workspace and open a tracked host agent session."""
        if reason := self._session_target_error(name):
            self.notify(reason, severity="warning")
            return
        if reason := self.jobs.busy_reason(name, self._sessions_now([name])):
            self.notify(reason, severity="warning")
            return
        # Reserving the session creates the workspace and deploys skills (jobs.prepare).
        path = self._workspace_dir(name)
        try:
            argv = list(command) if command else self._host_argv(name)
            last = LastUsed.load(self.repo)
            agent = (
                argv[0]
                if command or last.host_command
                else resolve_launch_defaults(self.cfg, last).agent
            )
            spec = LaunchSpec(branch=name, agent=agent)
            mode = launchers.effective_mode(self.cfg.ui.terminal_mode())
            if mode != "inline":
                job = self.jobs.record_external(
                    spec, argv, lambda: self._sessions_now([name]), host=True
                )
                try:
                    launch = launchers.external_launch(
                        mode,
                        launchers.host_command(job.launch_argv(), job.summary_path),
                        name,
                        path,
                        self.cfg.ui.terminal_command,
                    )
                    launchers.start(launch, cwd=path)
                except (OSError, ValueError, launchers.LaunchError):
                    self.jobs.discard(job)
                    raise
                self._remember_host_command(command)
                self._record_run(job)
                self._report_preparation()
                self.notify(
                    f"{name}: host agent ({Path(argv[0]).name}) {launch.message}", timeout=8
                )
                self.call_later(self.refresh_data)
                return
            with (
                self.jobs.interactive(
                    spec, lambda: self._sessions_now([name]), argv=argv, host=True
                ) as job,
                self._suspended(),
            ):
                self._record_run(job)
                print(f"\n── sbx-tui: host agent on {name} ──\n{shlex.join(argv)}\n", flush=True)
                self._print_preparation()
                try:
                    job.exit_code = terminal.run_shared(job.launch_argv(), cwd=path)
                except OSError:
                    job.exit_code = 127
                    raise
                self._remember_host_command(command)  # it started
                if job.exit_code:
                    with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
                        input(
                            f"\n── host agent exited with {job.exit_code}; "
                            "press Enter to return to sbx-tui ──"
                        )
            self.call_later(self.refresh_data)
        except BusyError as exc:
            self.notify(str(exc), severity="warning")
        except PreparationError as exc:
            self._report_preparation()
            self.notify(str(exc), severity="error", timeout=10)
        except (OSError, ValueError, launchers.LaunchError) as exc:
            self._report_preparation()  # what was deployed before the launch failed
            self.notify(f"{name}: could not start host agent: {exc}", severity="error")

    def _workspace_dir(self, name: str) -> Path:
        """The repository for the working copy, else the bookmark's sandbox workspace."""
        branch = self.branch(name)
        if branch is not None and branch.working_copy:
            return self.repo
        return workspace_path(self.repo, name, self.worktree_dir)

    def _ensure_workspace_locked(self, name: str, *, deploy: bool = False) -> Path | None:
        """Get or create the row's workspace with jobs.lock held by the caller.

        ``deploy``: also deploy workspace skills, if the workspace is idle.
        None, after a notice, when it cannot be created now."""
        path = self._workspace_dir(name)
        if name == WORKING_COPY:
            return self.repo
        try:
            self.jobs.load()
            busy = self.jobs._busy_reason(name, self._sessions_now([name]))
            if busy and not path.exists():
                self.notify(f"{name}: workspace not created yet; try again", severity="warning")
                return None
            self.workspaces.prepare(self.cfg, name, sandbox=False, deploy=deploy and not busy)
        except PreparationError as exc:
            self.notify(str(exc), severity="error", timeout=10)
            return path if deploy and path.is_dir() else None  # the editor can inspect a stray path
        except OSError as exc:
            self.notify(f"{name}: could not create a workspace: {exc}", severity="error")
            return None
        finally:
            self._report_preparation()
        return path

    def _open_editor(self, name: str) -> None:
        try:
            with self.jobs._locked():
                path = self._ensure_workspace_locked(name, deploy=True)
        except OSError as exc:
            self.notify(f"{name}: could not open workspace: {exc}", severity="error")
            return
        if path is None:
            return
        if self.cfg.ui.editor_command:
            try:
                tokens = launchers.fill_command(self.cfg.ui.editor_command, {"path": str(path)})
                if "{path}" not in self.cfg.ui.editor_command:
                    tokens.append(str(path))
                proc = subprocess.Popen(
                    tokens,
                    cwd=path,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                reap_later(proc)
            except (OSError, ValueError) as exc:
                self.notify(f"editor failed: {exc}", severity="error")
            return
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        try:
            with self._suspended(), terminal.preserved():
                subprocess.call([*shlex.split(editor), str(path)], cwd=path)
        except KeyboardInterrupt:
            pass
        except (OSError, ValueError) as exc:
            self.notify(f"editor failed: {exc}", severity="error")

    def action_preview(self) -> None:
        """P: last run details, history and the interactive command for each selected row."""
        chosen = self._action_branches()
        if not chosen:
            return
        last = LastUsed.load(self.repo)
        d = resolve_launch_defaults(self.cfg, last)
        sections = []
        for name in chosen:
            parts = []
            job = self.jobs.jobs.get(name)
            if job is not None:
                parts.append("\n".join(self._job_details(job)))
            session = self.sessions.get(name)
            if session is not None and (job is None or not job.running):
                started = _ts(session.started_at)
                phase = (
                    f" · {session.phase}"
                    if session.phase and session.phase not in ("executing", "running")
                    else ""
                )
                parts.append(
                    f"busy (other): {session.agent} session {session.session_id}"
                    + phase
                    + (f" since {_clock(started)}" if started else "")
                )
            if history := self._history_lines(name):
                parts.append("history\n" + "\n".join(history))
            if tasks := self.tasks.for_bookmark(name):
                parts.append("tasks (:& / :*)\n" + "\n".join(map(self._task_line, tasks)))
            try:
                spec = LaunchSpec(
                    branch=name,
                    agent=d.agent,
                    model=d.model,
                    effort=d.effort,
                    fast=d.fast,
                    gateway=d.gateway,
                    providers=custom_providers(self.cfg, last, d.agent),
                    persist_history=self.cfg.sandbox.persist_agent_history,
                )
                command = self._spec_preview(spec)
            except ConfigError as exc:
                command = f"! {exc}"
            parts.append(f"interactive command\n{command}")
            try:
                host_command = shlex.join(self._host_argv(name))
            except ValueError as exc:
                host_command = f"! {exc}"
            parts.append(f"host agent command (I)\n{host_command}")
            body = "\n\n".join(parts)
            sections.append(f"── {name} ──\n{body}" if len(chosen) > 1 else body)
        branch = self.branch(chosen[0])
        title = (
            (branch.label if branch is not None else chosen[0])
            if len(chosen) == 1
            else f"{len(chosen)} bookmarks"
        )
        self.push_screen(MessageScreen(title, "\n\n".join(sections)))

    def action_op_log(self) -> None:
        """O: every creation, merge, rebase and run, starting at the highlighted bookmark."""
        name = self.selected_branch_name()
        head = self.graph.state.head(name) if name else None
        self.push_screen(OpLogScreen(self.graph, self.jobs, head.id if head else None))

    def action_tasks(self) -> None:
        """T: every host task across the workspaces, starting on the highlighted row's."""
        self.push_screen(TasksScreen(self.tasks, self.selected_branch_name()))

    def action_cleanup_workspaces(self) -> None:
        self._cleanup_workspaces()

    @work(exclusive=True, group="cleanup")
    async def _cleanup_workspaces(self) -> None:
        """List every workspace, let the user pick, then remove; removal re-checks each one."""
        try:
            found = await asyncio.to_thread(
                find_workspaces,
                self.backend,
                self.cfg,
                state_dir=self.jobs.state_dir,
                sessions_dir=self.sessions_dir,
            )
        except (VcsError, OSError) as exc:
            self.notify(f"cleanup failed: {exc}", severity="error", timeout=8)
            return
        if not found:
            body = f"No workspaces found besides {self.repo}."
            self.push_screen(MessageScreen("nothing to clean up", body))
            return
        chosen = await self.push_screen_wait(CleanupScreen(found))
        if isinstance(chosen, ForceRemove):
            await self._force_remove_workspace(chosen.workspace)
            return
        if not chosen:
            return
        try:
            async with self._history_lock:
                results, deleted = await asyncio.to_thread(self._remove_workspaces, chosen)
        except (VcsError, OSError) as exc:
            self.notify(f"cleanup failed: {exc}", severity="error", timeout=8)
            return
        removed = sum(line.startswith("removed") for line in results)
        done = [f"removed {removed} workspace{'' if removed == 1 else 's'}"] if removed else []
        if deleted:
            done.append(f"deleted {', '.join(deleted)} (u restores)")
        self.notify("; ".join(done) or "nothing removed")
        if any(line.startswith(("skipped", "kept")) for line in results):
            self.push_screen(MessageScreen("workspace cleanup", "\n".join(results)))
        await self.refresh_data()

    def _remove_workspaces(self, chosen: list[Workspace]) -> tuple[list[str], list[str]]:
        """Remove the chosen rows; the bookmarks they delete can be restored with u."""
        with self.graph.transaction() as state:
            commits: dict[str, str] = {}
            for ws in chosen:
                if ws.branch:
                    with contextlib.suppress(VcsError):  # removal rechecks and reports it
                        commits[ws.branch] = self.backend._bookmark_commit(ws.branch)
            results = remove_workspaces(
                self.backend,
                self.cfg,
                chosen,
                state_dir=self.jobs.state_dir,
                sessions_dir=self.sessions_dir,
            )
            existing = {b.name for b in self.backend.list_branches()} if commits else set()
            items = [
                UndoItem(name, state.current.pop(name, ""), commit)
                for name, commit in commits.items()
                if name not in existing
            ]
            if items:
                state.push_undo(UndoEntry("delete", items))
        return results, [item.bookmark for item in items]

    async def _force_remove_workspace(self, ws: Workspace) -> None:
        try:
            body = await asyncio.to_thread(force_removal_details, ws)
        except OSError as exc:
            self.notify(f"cannot list files for deletion: {exc}", severity="error", timeout=8)
            return
        if not await self.push_screen_wait(
            ConfirmScreen(f"force-delete {ws.name}?", body, "delete")
        ):
            return
        try:
            result = await asyncio.to_thread(
                force_remove_workspace,
                self.backend,
                self.cfg,
                ws,
                expected_details=body,
                state_dir=self.jobs.state_dir,
                sessions_dir=self.sessions_dir,
            )
        except (VcsError, OSError) as exc:
            result = f"skipped {ws.name}: {exc}"
        removed = result.startswith("force-removed")
        self.notify(result, severity="information" if removed else "error", timeout=8)
        await self.refresh_data()

    def action_cancel(self) -> None:
        """x: cancel a run, harder on the second press, forget it on the third.

        Asks first before the first signal reaches several runs at once."""
        chosen = {}
        fresh = []
        for name in self._action_branches():
            job = self.jobs.jobs.get(name)
            tasks = self.tasks.running(name)
            chosen[name] = (dataclasses.replace(job) if job else None, {t.id for t in tasks})
            if job and job.running and not self.jobs.cancel_started(name):
                fresh.append(f"{name}  {job.spec.label()}")
            fresh.extend(
                f"{name}  {t.display_line}" for t in tasks if not self.tasks.cancel_requested(t.id)
            )
        if len(fresh) < 2:
            self._cancel(chosen)
            return

        def decided(confirmed: bool | None) -> None:
            if confirmed:
                self._cancel(chosen)

        body = (
            "\n".join(fresh)
            + "\n\nEach gets a graceful stop request. Pressing x again escalates without asking."
        )
        self.push_screen(ConfirmScreen(f"cancel {len(fresh)} runs?", body, "cancel"), decided)

    @work(group="cancel")
    async def _cancel(self, chosen: dict[str, tuple[JobRecord | None, set[str]]]) -> None:
        for name, (job, task_ids) in chosen.items():
            # Running tasks first: a finished run's status should not hide them.
            messages = self.tasks.cancel(name, only=task_ids) if task_ids else []
            if job is not None and (not task_ids or job.running):
                try:
                    message, forgotten = await asyncio.to_thread(
                        self.jobs.cancel_selected, job, self.sessions
                    )
                except OSError as exc:
                    self.notify(f"{name}: could not update the run record: {exc}", severity="error")
                else:
                    messages.append(message)
                    if forgotten:
                        self._record_forgotten(job)
            for message in messages or [f"{name}: nothing to cancel"]:
                self.notify(message)
        self._render_table()

    def _record_forgotten(self, job: JobRecord) -> None:
        """Give the run node the outcome its job record took with it."""
        commit = ""
        if job.running:  # SIGKILLed, or a stuck record forgotten without a signal
            status = (
                "interrupted"
                if (job.mode == "background" and job.pid > 0) or job.stop_requested
                else "unknown"
            )
        else:
            status = job.status
            branch = self.branch(job.branch)
            # Only a listing made after the run ended shows the commit it left.
            if branch is not None and job.ended_at and _ts(job.ended_at) <= self._listed_at:
                commit = branch.commit
        try:
            with self.graph.transaction() as state:
                state.record_outcome(job, status, commit)
        except OSError as exc:
            self.notify(f"{job.branch}: outcome not recorded in the history: {exc}")

    async def action_refresh(self) -> None:
        await self.refresh_data()
        self.refresh()

    def _review_project_config(self) -> bool:
        """Show a new or changed project config for review; reload once decided.

        Returns whether a review was opened.
        """
        project = ProjectTrust.check(self.repo)
        files, warnings = WorkflowTrust.scan(self.repo)
        for warning in warnings:
            self.notify(warning, severity="warning", timeout=10)
        pending = [item for item in [project, *files] if item.needs_review]
        if not pending:
            return False

        def review_next() -> None:
            if not pending:
                self.call_later(self._reload_config)
                return
            trust = pending.pop(0)
            try:
                if isinstance(trust, ProjectTrust):
                    candidate = load_candidate(trust, self.config_path)
                else:
                    candidate = load_workflow_candidate(trust, self.repo, self.config_path)
            except ConfigError as exc:
                label = "Project config" if isinstance(trust, ProjectTrust) else str(trust.path)
                self.notify(f"{label} not trusted: {exc}", severity="error")
                review_next()
                return

            def decided(trusted: bool | None) -> None:
                if not trusted:
                    self.notify(trust.describe(), severity="warning", timeout=10)
                else:
                    try:
                        trust.trust(self.repo)
                    except ConfigError as exc:
                        self.notify(str(exc), severity="error")
                review_next()

            if isinstance(trust, ProjectTrust):
                body = (
                    "This file comes with the repository. It can set commands that run on this "
                    "machine (sandbox.command, ui.*_command, [commands]) and loosen the sandbox "
                    "(network, credentials, extra_args). "
                )
                label = "project config"
                title = "trust the project config?"
            else:
                body = (
                    "This workflow file comes with the repository. Its [commands] are shell "
                    "scripts that run on this machine, and its [actions.*] prompts start "
                    "sandboxed agent runs. "
                )
                label = f"workflow {trust.path.stem}"
                title = f"trust {label}?"
            if trust.trusted is not None:
                title = f"{label} changed"
            body += (
                f"Trusting it copies it to {trust.trusted_path}; "
                "later changes are shown here again before they take effect."
            )
            if candidate.warnings:
                body += "\n\n" + "\n".join(f"Warning: {warning}" for warning in candidate.warnings)
            body += "\n\n" + trust.diff()
            self.push_screen(ConfirmScreen(title, body, "trust"), decided)

        review_next()
        return True

    async def action_reload_config(self) -> None:
        """Reload both config files, keeping the current settings on error."""
        if not self._review_project_config():
            await self._reload_config()

    async def _reload_config(self) -> None:
        try:
            cfg = load(self.repo, self.config_path)
        except ConfigError as exc:
            self.notify(f"Config reload failed: {exc}", severity="error")
            return
        if self.dry_run and "--dry-run" not in cfg.sandbox.extra_args:
            cfg.sandbox.extra_args.append("--dry-run")
        self.cfg = cfg
        self.jobs.cfg = cfg
        self.default_start = cfg.project.default_branch_start
        self._refresh_timer.stop()
        self._refresh_timer = self.set_interval(cfg.ui.refresh_seconds, self.refresh_data)
        self.show_cheatsheet(cfg.ui.cheatsheet)
        self.capabilities = self._cached_capabilities()
        self._refresh_capabilities()
        await self.refresh_data()
        self.notify("Configuration reloaded")
        self._notify_config_warnings()

    def _notify_config_warnings(self) -> None:
        for warning in self.cfg.warnings:
            self.notify(warning, severity="warning", timeout=10)
        for path, problem in self.cfg.workflow_problems:
            self.notify(f"{path}: {problem}", severity="error", timeout=10)

    def action_toggle_cheatsheet(self) -> None:
        self.show_cheatsheet(not self.cheatsheet_visible)

    def action_config_profiles(self) -> None:
        editors: dict[ConfigScope, Editor] = {
            "project": Editor("project", self.repo, self.config_path),
            "global": Editor("global", self.repo, self.config_path),
        }

        def refresh_profiles() -> None:
            cfg = load(self.repo, self.config_path)
            self.cfg.profiles = cfg.profiles
            self.cfg.profile_sources = cfg.profile_sources

        def save(name: str, profile: AgentProfile) -> None:
            editors["project"].save_profile(name, profile)
            refresh_profiles()

        def delete(name: str, scope: ConfigScope) -> None:
            if not editors[scope].delete_profile(name):
                raise ConfigError(f"Profile {name!r} is already absent from the {scope} config")
            refresh_profiles()

        def edited(result: ProfileEdit | None) -> None:
            if result is None:
                return
            operation, scope = result
            preposition = "to" if operation == "saved" else "from"
            self.notify(f"Agent profile {operation} {preposition} {scope} config")
            if scope == "project":
                self._review_project_config()

        paths = {scope: editor.path for scope, editor in editors.items()}
        screen = ProfilesScreen(self.cfg, LastUsed.load(self.repo), save, delete, paths)
        self.push_screen(screen, edited)

    def show_cheatsheet(self, visible: bool) -> None:
        """Show the sheet when it fits, otherwise keep the one-line help hint."""
        self.cheatsheet_visible = visible
        self.main.update_help_layout()

    def action_help(self) -> None:
        extra = []
        if self.cfg.commands:
            extra.append(
                (
                    "configured commands",
                    tuple((f":{n}", _summary_line(c)) for n, c in self.cfg.commands.items()),
                )
            )
        if self.cfg.actions:
            extra.append(
                (
                    "agent actions (each target)",
                    tuple(
                        (f":{n}", a.prompt.strip().splitlines()[0])
                        for n, a in self.cfg.actions.items()
                    ),
                )
            )
        if self.cfg.workflows:
            extra.append(
                (
                    "workflows",
                    tuple(
                        (
                            f":workflow {name}",
                            " → ".join((workflow.planning_action, *workflow.steps)),
                        )
                        for name, workflow in self.cfg.workflows.items()
                    ),
                )
            )
        if self.cfg.leader:
            mapped = tuple(
                (self.cfg.ui.leader + k, f":{line.removeprefix(':')}")
                for k, line in self.cfg.leader.items()
            )
            extra.append(("leader mappings", mapped))
        self.push_screen(HelpScreen(tuple(extra)))

    # ------------------------------------------------------------ commands

    def action_doctor(self) -> None:
        checks = doctor.check_comparisons(self.branches, self.cfg.project.main_branch)
        body = (
            f"Repository: {self.repo}\n\n"
            "Comparisons from the current bookmark list (? means unavailable).\n"
            "↑ commits ahead · ↓ commits behind · Δ files differing between tips\n\n"
            + "\n\n".join(check.render() for check in checks)
            + "\n\nsbx-tui doctor\n\n"
        )
        self._show_doctor_report(body)

    @work(group="doctor")
    async def _show_doctor_report(self, body: str) -> None:
        report = MessageScreen("doctor", body + "Running checks…")
        await self.push_screen(report)
        try:
            output, _ = await asyncio.to_thread(doctor.report, self.repo, self.config_path)
        except (OSError, UnicodeError) as exc:
            output = f"Doctor checks failed: {exc}"
        if report in self.screen_stack:
            report.update_body(body + output)

    @work(group="init")
    async def _init(self) -> None:
        report = MessageScreen("initialization", "Writing missing configuration and guidance…")
        await self.push_screen(report)
        try:
            messages = await asyncio.to_thread(
                lambda: list(initialization.initialize(self.repo, self.config_path))
            )
        except ConfigError as exc:
            if report in self.screen_stack:
                report.update_body(f"Initialization failed: {exc}")
            self.notify(f"Initialization failed: {exc}", severity="error")
            return
        if report in self.screen_stack:
            report.update_body("\n".join(messages))
        await self._reload_config()
        if models_mod.load_store() is None and not any(
            worker.group == "models" for worker in self.workers
        ):
            self._update_models()

    def _cached_capabilities(self) -> capabilities.Capabilities:
        try:
            command = self.cfg.sandbox_command()
        except ConfigError:
            return capabilities.fallback()
        return capabilities.cached(command, self.repo)

    def _discover_capabilities(self, command: list[str]) -> capabilities.Capabilities:
        """Runs in a worker thread: probes only when the cache is stale."""
        return capabilities.refresh(command, self.repo)

    @work(group="capabilities", exclusive=True)
    async def _refresh_capabilities(self) -> None:
        try:
            command = self.cfg.sandbox_command()
        except ConfigError:
            return
        caps = await asyncio.to_thread(self._discover_capabilities, command)
        try:
            if tuple(self.cfg.sandbox_command()) != caps.command:
                return  # the config changed meanwhile; its own refresh follows
        except ConfigError:
            return
        self.capabilities = caps
        for screen in self.screen_stack:
            for controls in screen.query(AgentControls):
                controls.set_capabilities(caps)
            if isinstance(screen, (LaunchScreen, WorkflowProfilesScreen)):
                screen.capabilities_changed()

    @work(group="models")
    async def _update_models(self, source: str = models_mod.DEFAULT_SOURCE) -> None:
        if "://" not in source:
            try:
                source = str(self.repo / Path(source).expanduser())
            except RuntimeError as exc:
                self.notify(f"models: {exc}", severity="error")
                return
        self.notify("Updating model catalog…")
        try:
            path, store = await asyncio.to_thread(models_mod.update, source)
        except models_mod.ModelsError as exc:
            self.notify(f"models: {exc}", severity="error", timeout=8)
            return
        self.notify(f"models: {models_mod.describe(store)} -> {path}", timeout=8)

    def action_command_line(self) -> None:
        screen = CommandScreen(
            self.command_history,
            self.repo,
            command_names=self.cfg.commands,
            action_names=self.cfg.actions,
        )

        def entered(line: str | None) -> None:
            if line:
                self.command_history.add(line)
                # After the screen is gone: a shell command suspends the TUI.
                self.call_after_refresh(self.run_command, line)

        self.push_screen(screen, entered)

    def leader_key(self, event: events.Key) -> bool:
        """The leader, then keys spelling a [leader] mapping, run its command line.

        Returns whether the key was taken: every key while a mapping is half
        typed, so an unmapped one cannot trigger a binding by accident.
        """
        char = event.character if event.is_printable else None
        if self._leader.pending is None:
            if not char or char != self.cfg.ui.leader:
                return False
            self._leader.start()
        elif char is None:  # esc, arrows, …: give up on the mapping
            self._leader.cancel()
        else:
            typed = self._leader.pending + char
            line = self._leader.feed(char, self.cfg.leader)
            if line is not None:
                self.call_after_refresh(self.run_command, line)
            elif self._leader.pending is None:
                self.notify(f"no leader mapping {self.cfg.ui.leader}{typed}", severity="warning")
        self._show_pending()
        return True

    async def run_command(self, line: str) -> None:
        """Run a command line as typed after ``:``."""
        try:
            command = commands.parse(line, self.cfg.commands, self.cfg.actions)
        except commands.CommandError as exc:
            self.notify(str(exc), severity="error")
            return
        warning = command_warning(self.cfg.commands, command.name)
        if warning:

            def decided(confirmed: bool | None) -> None:
                if confirmed:
                    self.call_later(self._dispatch_command, command)

            self.push_screen(ConfirmScreen(f"run :{command.line}?", warning, "run"), decided)
            return
        await self._dispatch_command(command)

    async def _dispatch_command(self, command: commands.Command) -> None:
        if command.action:
            self._run_action(command)
        elif command.each:
            self._run_each(command)
        elif command.background:
            self._run_background(command)
        elif command.builtin == "quit":
            await self.action_quit()
        elif command.builtin == "help":
            self.action_help()
        elif command.builtin == "init":
            if any(worker.group == "init" for worker in self.workers):
                self.notify("Initialization already running")
            else:
                self._init()
        elif command.builtin == "doctor":
            self.action_doctor()
        elif command.builtin == "update-models":
            if any(worker.group == "models" for worker in self.workers):
                self.notify("Model catalog update already running")
            else:
                self._update_models(*command.argv)
        elif command.builtin == "refresh":
            await self.action_refresh()
        elif command.builtin == "reload":
            await self.action_reload_config()
        elif command.builtin == "config-profiles":
            self.action_config_profiles()
        elif command.builtin == "host":
            self._open_host_agents(command.argv)
        elif command.builtin == "workflow":
            self._run_workflow(command)
        elif command.builtin == "reorganise":
            self._open_reorganise(*command.argv)
        else:
            self._run_shell(command)

    def _shell_env(self) -> dict[str, str]:
        """Repository commands receive the highlighted bookmark's context."""
        name = self.selected_branch_name() or ""
        workspace = self._workspace_dir(name) if name else None
        return {
            **os.environ,
            "SBX_REPO": str(self.repo),
            "SBX_BOOKMARK": name,
            "SBX_WORKSPACE": str(workspace) if workspace and workspace.is_dir() else "",
        }

    def _run_shell(self, command: commands.Command) -> None:
        """Run a shell command in this terminal, like vim's ``:!``, then wait for Enter."""
        try:
            with self._suspended():
                shown = (
                    command.line
                    if command.line.startswith("!")
                    else f"{command.line} → {command.script}"
                )
                print(f"\n── sbx-tui: :{shown} ──\n", flush=True)
                code = terminal.run_shared(
                    ["sh", "-c", command.script], cwd=self.repo, env=self._shell_env()
                )
                with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
                    input(f"\n── exited with {code}; press Enter to return to sbx-tui ──")
        except OSError as exc:
            self.notify(f"could not run :{command.line}: {exc}", severity="error")
            return
        if code:
            self.notify(f":{command.line} exited with {code}", severity="warning")
        self.call_later(self.refresh_data)  # the command may have changed bookmarks

    def _run_background(self, command: commands.Command) -> None:
        """``:&``: run once in the repository, tracked under the working copy."""
        try:
            self.tasks.start(
                WORKING_COPY, command.line, command.script, self.repo, self._shell_env()
            )
        except OSError as exc:
            self.notify(f"could not run :{command.line}: {exc}", severity="error")
            return
        self.notify(f":{command.line} started in repository (T shows tasks, x on @ cancels)")
        if self.jobs.busy_reason(WORKING_COPY, self.sessions):
            self.notify("@: an agent session is still changing these files", severity="warning")
        self._render_table()

    def _confirm_targets(
        self, targets: list[str], title: str, body: str, verb: str, go: Callable[[], None]
    ) -> None:
        """Run ``go`` at once for a few targets, else after asking with their list."""
        if len(targets) <= EDITOR_BATCH and not body:
            go()
            return

        def decided(confirmed: bool | None) -> None:
            if confirmed:
                go()

        listed = "\n".join(b.label if (b := self.branch(n)) else n for n in targets)
        self.push_screen(ConfirmScreen(title, f"{listed}\n\n{body}".rstrip(), verb), decided)

    def _run_each(self, command: commands.Command) -> None:
        """``:*``: start the shell command in each target's workspace, in parallel."""
        targets = self._action_branches()
        if not targets:
            return

        def go() -> None:
            started, busy = [], []
            for name in targets:
                try:
                    with self.jobs._locked():
                        path = self._ensure_workspace_locked(name)
                        if path is None:
                            continue
                        env = {
                            **os.environ,
                            "SBX_REPO": str(self.repo),
                            "SBX_BOOKMARK": name,
                            "SBX_WORKSPACE": str(path),
                        }
                        self.tasks.start(name, command.line, command.script, path, env)
                except OSError as exc:
                    self.notify(f"{name}: could not run :{command.line}: {exc}", severity="error")
                    continue
                started.append(name)
                if self.jobs.busy_reason(name, self.sessions):
                    busy.append(name)
            if started:
                where = started[0] if len(started) == 1 else f"{len(started)} workspaces"
                self.notify(f":{command.line} started in {where} (l shows output, x cancels)")
            if busy:
                self.notify(
                    f"{', '.join(busy)}: an agent session is still changing these files",
                    severity="warning",
                )
            self._render_table()

        self._confirm_targets(
            targets,
            f"run :{command.line} in {len(targets)} workspaces?",
            "",
            "run",
            go,
        )

    def _initial_selection(self, last: LastUsed, choice: StepChoice) -> Selection:
        """A step's selection: persona choices start at the remembered or default provider."""
        if choice.kind != "persona":
            return Selection(choice)
        return Selection(choice, capabilities.default_provider(self.cfg, last, self.capabilities))

    def _level_line(self, spec: LaunchSpec) -> str:
        return security.level_hint(
            self.cfg,
            security.effective_level(self.cfg, spec),
            spec.agent,
            providers=spec.providers,
            gateway=spec.gateway,
            caps=self.capabilities,
            compact=True,
        )

    def _action_spec(
        self,
        action: Action,
        name: str,
        last: LastUsed,
        selection: Selection,
        *,
        mode: Mode = "background",
        extra: str = "",
    ) -> LaunchSpec:
        """The launch spec of an action run or workflow step; ConfigError when the
        selection cannot launch (e.g. the provider lacks the persona's tier)."""
        settings = resolve_selection(self.cfg, last, selection, action)
        return LaunchSpec.from_setup(
            settings, name, mode, action.render(name, self.main_name() or "", extra)
        )

    def _run_workflow(self, command: commands.Command) -> None:
        if not command.argv:
            names = ", ".join(self.cfg.workflows)
            self.notify(f"Use :workflow NAME [TOPIC]\nConfigured workflows: {names or 'none'}")
            return
        name = command.argv[0]
        workflow = self.cfg.workflows.get(name)
        if workflow is None:
            self.notify(f"Unknown workflow {name!r}; use :workflow to list names", severity="error")
            return
        targets = self._action_branches()
        if not targets:
            return
        if len(targets) != 1 or targets[0] == WORKING_COPY:
            self.notify("Select one bookmark for the workflow", severity="warning")
            return
        branch = targets[0]
        if self.queue.get(branch).workflow_in_progress():
            self.notify(WORKFLOW_BUSY.format(branch=branch), severity="error", timeout=8)
            return
        review_base = ""
        if HUMAN_REVIEW in workflow.steps:
            main = self.branch(self.main_name() or "")
            if main is None or not main.commit:
                self.notify(
                    "human review needs a local, unambiguous main bookmark", severity="error"
                )
                return
            review_base = main.commit
        last = LastUsed.load(self.repo)
        stages: list[Stage] = []
        for index, action in enumerate((workflow.planning_action, *workflow.steps)):
            if index and action == HUMAN_REVIEW:
                stages.append(Stage("Human review", None, "bookmark diff", None))
                continue
            if index and action.startswith(HOST_STEP_PREFIX):
                command_name = action.removeprefix(HOST_STEP_PREFIX)
                stages.append(
                    Stage(command_name, None, "host command", None, self.cfg.commands[command_name])
                )
                continue
            choice, warning = initial_choice(self.cfg, last, action, self.cfg.actions[action])
            if warning:
                self.notify(f"{warning}; using {choice.label()}", severity="warning")
            mode = "background"
            if index == 0:
                mode = "interactive" if workflow.first_step_interactive else "queued"
            stages.append(
                Stage(action, self.cfg.actions[action], mode, self._initial_selection(last, choice))
            )

        def chosen(choices: list[Selection] | None) -> None:
            if choices is not None:
                try:
                    self._start_workflow(
                        name, workflow, branch, last, choices, command.args, review_base
                    )
                except ConfigError as exc:
                    self.notify(str(exc), severity="error", timeout=8)

        self.push_screen(
            WorkflowProfilesScreen(f"workflow {name} on {branch}", self.cfg, last, stages),
            chosen,
        )

    def _start_workflow(
        self,
        name: str,
        workflow: Workflow,
        branch: str,
        last: LastUsed,
        choices: list[Selection],
        topic: str,
        review_base: str,
    ) -> None:
        """Start ``workflow`` with one chosen profile per stage, planning first."""
        spec = self._action_spec(
            self.cfg.actions[workflow.planning_action],
            branch,
            last,
            choices[0],
            mode="interactive" if workflow.first_step_interactive else "background",
            extra=topic,
        )
        if workflow.pass_state_keys:
            keys = ", ".join(workflow.pass_state_keys)
            spec.prompt_text += f"\nInclude these keys in the final report state: {keys}.\n"
        agent_choices = iter(choices[1:])
        steps: list[WorkflowStep] = []
        last_agent = spec
        for action in workflow.steps:
            if action == HUMAN_REVIEW:
                steps.append((action, None))
            elif action.startswith(HOST_STEP_PREFIX):
                steps.append((action, self.cfg.commands[action.removeprefix(HOST_STEP_PREFIX)]))
            else:
                last_agent = self._action_spec(
                    self.cfg.actions[action], branch, last, next(agent_choices)
                )
                steps.append((action, last_agent))
        if workflow.result_state_keys:
            keys = ", ".join(workflow.result_state_keys)
            last_agent.prompt_text += f"\nInclude these keys in the final report state: {keys}.\n"
        if self._sandbox_dry_run():

            def chosen_label(stage: LaunchSpec, selection: Selection) -> str:
                if stage.persona:
                    row = catalogue.ROW_BY_ID.get(stage.provider)
                    return (
                        f"persona {stage.persona} · provider {row.label if row else stage.provider}"
                    )
                # A profile deleted while the picker was open resolves as Custom.
                kind = selection.choice.kind
                return "profile " + (
                    stage.profile or ("action settings" if kind == "action" else "custom")
                )

            agent_choices = iter(choices)
            preview = []
            for action, stage in [(workflow.planning_action, spec), *steps]:
                if isinstance(stage, LaunchSpec):
                    chosen = chosen_label(stage, next(agent_choices))
                    level = self._level_line(stage)
                    preview.append(
                        f"{action} ({stage.mode}) · {chosen} · {stage.label()}\n"
                        + (f"{level}\n" if level else "")
                        + stage.prompt_text
                    )
                elif isinstance(stage, str):
                    preview.append(
                        f"{action.removeprefix(HOST_STEP_PREFIX)} (host command)\n{stage}"
                    )
                else:
                    preview.append("Human review (entire bookmark diff)")
            self.push_screen(MessageScreen(f"Workflow {name} on {branch}", "\n\n".join(preview)))
            return
        self._start_launch(
            spec,
            remember_defaults=False,
            workflow=WorkflowRun(
                name,
                workflow.planning_action,
                steps,
                workflow.pass_state_keys,
                workflow.result_state_keys,
                review_base=review_base,
            ),
        )

    def _run_action(self, command: commands.Command) -> None:
        """``:NAME`` for an [actions] entry: a background sandbox run on each target."""
        action = self.cfg.actions[command.action]
        targets = self._action_branches()
        if not targets:
            return
        eligible, skipped = [], []
        for name in targets:
            reason = self._session_target_error(name)
            (skipped if reason else eligible).append(reason or name)
        for reason in skipped:
            self.notify(f"skipped: {reason}", severity="warning")
        if not eligible:
            return
        last = LastUsed.load(self.repo)
        choice, warning = initial_choice(self.cfg, last, command.action, action)
        selection = self._initial_selection(last, choice)
        try:
            specs = [
                self._action_spec(action, name, last, selection, extra=command.args)
                for name in eligible
            ]
        except ConfigError as exc:
            self.notify(f":{command.action}: {exc}", severity="error", timeout=8)
            return

        def go() -> None:
            self.clear_branch_selection()
            for spec in specs:
                # Each start re-lists bookmarks and rechecks sessions, as r does.
                self.call_after_refresh(self._start_launch, spec, remember_defaults=False)

        profile = f" with profile {specs[0].profile}" if specs[0].profile else ""
        if specs[0].persona:
            profile = f" as persona {specs[0].persona}"
        body = (
            f"Each starts or queues :{command.action} as an unsupervised "
            f"{specs[0].label()} run{profile}."
        )
        level, default = security.effective_level(self.cfg, specs[0]), project_level(self.cfg)
        below = level is not None and default is not None and level < default
        if level is not None:
            body += f"\n{self._level_line(specs[0])}"
        if below:
            body = f"This run uses level {level}, below the project default {default}.\n\n{body}"
        if warning:
            body = f"{warning}. Use {choice.label()} for this run?\n\n{body}"
            if specs[0].extra_args:
                body += f"\nProfile arguments: {shlex.join(specs[0].extra_args)}"
        elif len(eligible) == 1 and not below:
            go()
            return
        title = f"start :{command.action} on {len(eligible)} bookmark{'s' * (len(eligible) != 1)}?"
        if below:
            title = (
                f"start :{command.action} at level {level}, below the project default {default}?"
            )
        self._confirm_targets(eligible, title, body, "start", go)

    async def action_quit(self) -> None:
        """Quit, asking first while runs or sessions are still going (q and ctrl+q)."""
        jobs = self.jobs.jobs  # once: a worker's load() may swap in a new dict meanwhile
        running = sorted(name for name, job in jobs.items() if job.running)
        if not running or self._confirming_quit:  # ctrl+q again over the dialog quits
            self.exit()
            return

        def decided(confirmed: bool | None) -> None:
            self._confirming_quit = False
            if confirmed:
                self.exit()

        body = (
            "\n".join(f"{name}  {jobs[name].spec.label()}" for name in running)
            + "\n\nThey keep running after sbx-tui exits. Completion notifications wait "
            "until sbx-tui is started again in this repository."
        )
        title = f"quit with {len(running)} still running?"
        self._confirming_quit = True
        self.push_screen(ConfirmScreen(title, body, "quit"), decided)
