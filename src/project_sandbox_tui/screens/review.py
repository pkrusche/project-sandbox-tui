"""``=``: review changed files in each commit or in a direct comparison."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Collapsible, DataTable, Static

from project_sandbox_tui.commit_summary import Assessment
from project_sandbox_tui.review import SeenFiles
from project_sandbox_tui.vcs import FileChange, FileChanges, ReviewCommit
from project_sandbox_tui.widgets import KeyHints, PrefixKeys

STATUS_STYLES = {"A": "green", "D": "red", "M": "yellow", "R": "cyan", "C": "cyan"}
COLUMNS = ("seen", "status", "file", "lines", "size")


@dataclass(frozen=True)
class ReviewPosition:
    commit: str = ""
    row: int = 0


def human_size(size: int) -> str:
    """``812 B``, ``4.2 KiB``, ``13 MiB``."""
    if size < 1024:
        return f"{size} B"
    value = size / 1024
    units = ["KiB", "MiB", "GiB"]
    while value >= 1024 and len(units) > 1:
        value /= 1024
        units.pop(0)
    return f"{value:.1f} {units[0]}" if value < 10 else f"{value:.0f} {units[0]}"


def lines_cell(change: FileChange) -> Text:
    if change.added is None or change.removed is None:
        return Text("binary", style="dim")
    if not (change.added or change.removed):
        return Text("·", style="dim")  # renamed, mode change or empty file
    cell = Text()
    if change.added:
        cell.append(f"+{change.added}", style="green")
    if change.removed:
        if cell:
            cell.append(" ")
        cell.append(f"−{change.removed}", style="red")
    return cell


def size_cell(change: FileChange) -> Text:
    if change.status == "D":
        return Text("deleted", style="dim")
    if change.size is None:
        return Text("?", style="dim")
    return Text(human_size(change.size), justify="right")


class DiffReviewScreen(Screen[ReviewPosition]):
    DEFAULT_CSS = """
    DiffReviewScreen #review-title { height: 1; background: $panel; padding: 0 1; }
    DiffReviewScreen DataTable { height: 1fr; }
    DiffReviewScreen #review-config-changes { max-height: 12; }
    DiffReviewScreen #review-hint { height: auto; color: $text-disabled; padding: 0 1; }
    """

    BINDINGS = [
        Binding("q,escape,h", "back", "back", show=False),
        Binding("j", "cursor(1)", show=False),
        Binding("k", "cursor(-1)", show=False),
        Binding("ctrl+d", "page(1)", show=False),
        Binding("ctrl+u", "page(-1)", show=False),
        Binding("G", "bottom", show=False),
        Binding("g", "g_prefix", show=False),
        Binding("space", "toggle_seen", show=False),
        Binding("A", "toggle_all", show=False),
        Binding("l", "view_file", show=False),
        Binding("equals_sign", "view_unseen", show=False),
    ]

    HINTS = (
        "q back · j/k move · enter/l view file · space seen · "
        "= view unseen (all once seen) · A all seen / unseen"
    )

    def __init__(
        self,
        title: str,
        changes: FileChanges,
        seen: SeenFiles,
        view: Callable[[Sequence[FileChange]], None],
        *,
        position: ReviewPosition | None = None,
        config_changes: Sequence[str] = (),
    ) -> None:
        super().__init__()
        self.title_text = title
        self.files = changes.files
        self.seen_files = seen
        self.seen = seen.seen() & {f.key for f in self.files}
        self.view = view
        self._prefix = PrefixKeys()
        self._initial_row = position.row if position else 0
        self.config_changes = config_changes

    def compose(self) -> ComposeResult:
        yield Static("", id="review-title")
        if self.config_changes:
            with (
                Collapsible(title="Sandbox config changes", collapsed=False),
                VerticalScroll(id="review-config-changes"),
            ):
                yield Static(Text("\n".join(self.config_changes)), markup=False)
        table: DataTable[Text] = DataTable(cursor_type="row", zebra_stripes=False)
        yield table
        yield Static(KeyHints(self.HINTS), id="review-hint")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for key, label in zip(COLUMNS, ("", "", "file", "lines", "size"), strict=True):
            table.add_column(label, key=key)
        for index, change in enumerate(self.files):
            table.add_row(*self._cells(change), key=str(index))
        table.move_cursor(row=self._initial_row, animate=False)
        self._title()
        table.focus()

    def on_key(self, event: events.Key) -> None:
        self._prefix.other_key(event.key)

    def action_back(self) -> None:
        self.dismiss(self.position)

    @property
    def position(self) -> ReviewPosition:
        return ReviewPosition(row=self.current_row or 0)

    def _file_cell(self, change: FileChange) -> Text:
        return Text(change.display, style="dim" if change.key in self.seen else "")

    def _cells(self, change: FileChange) -> tuple[Text, ...]:
        seen = change.key in self.seen
        return (
            Text("✓", style="green") if seen else Text("●", style="bold"),
            Text(change.status, style=STATUS_STYLES.get(change.status, "")),
            self._file_cell(change),
            lines_cell(change),
            size_cell(change),
        )

    def _title(self) -> None:
        added = sum(f.added or 0 for f in self.files)
        removed = sum(f.removed or 0 for f in self.files)
        files = len(self.files)
        title = Text()
        title.append(f"diff {self.title_text}  ", style="bold")
        title.append(f"{files} file{'' if files == 1 else 's'} ")
        title.append(f"+{added}", style="green")
        title.append(" ")
        title.append(f"−{removed}", style="red")
        title.append(f"  ·  {len(self.seen)}/{files} seen", style="dim")
        self.query_one("#review-title", Static).update(title)

    @property
    def current_row(self) -> int | None:
        row = self.query_one(DataTable).cursor_row
        return row if 0 <= row < len(self.files) else None

    def _mark(self, rows: Sequence[int], seen: bool) -> None:
        keys = [self.files[row].key for row in rows]
        if seen:
            self.seen.update(keys)
        else:
            self.seen.difference_update(keys)
        try:
            self.seen_files.mark(keys, seen)
        except OSError as exc:
            self.notify(f"could not save seen files: {exc}", severity="error", markup=False)
        table = self.query_one(DataTable)
        for row in rows:
            for column, cell in zip(COLUMNS, self._cells(self.files[row]), strict=True):
                table.update_cell(str(row), column, cell)
        self._title()

    def action_toggle_seen(self) -> None:
        row = self.current_row
        if row is not None:
            self._mark([row], self.files[row].key not in self.seen)
            self.action_cursor(1)  # like marking bookmarks: mark and move on

    def action_toggle_all(self) -> None:
        self._mark(range(len(self.files)), len(self.seen) < len(self.files))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()  # the app opens a bookmark's log on the list's own RowSelected
        self.action_view_file()

    def action_view_file(self) -> None:
        row = self.current_row
        if row is not None:
            self.view([self.files[row]])

    def action_view_unseen(self) -> None:
        if self.files:
            self.view([f for f in self.files if f.key not in self.seen] or self.files)

    def action_cursor(self, step: int) -> None:
        table = self.query_one(DataTable)
        if self.files:
            table.move_cursor(
                row=min(max(table.cursor_row + step, 0), len(self.files) - 1), animate=False
            )

    def action_page(self, direction: int) -> None:
        self.action_cursor(direction * max(1, self.query_one(DataTable).size.height // 2))

    def action_bottom(self) -> None:
        self.action_cursor(len(self.files))

    def action_g_prefix(self) -> None:
        if self._prefix.press("g"):
            self.action_cursor(-len(self.files))


class CommitReviewScreen(DiffReviewScreen):
    """The file review view, repeated for each commit from main to a bookmark."""

    DEFAULT_CSS = """
    CommitReviewScreen #review-commit { height: 1; background: $panel; padding: 0 1; }
    CommitReviewScreen #review-assessment {
        height: auto; max-height: 40%; overflow-y: auto; background: $panel;
        border: round $accent; border-title-color: $accent; border-title-style: bold;
        padding: 0 1;
    }
    """

    BINDINGS = [
        Binding("left_square_bracket", "commit(-1)", show=False),
        Binding("right_square_bracket", "commit(1)", show=False),
        Binding("s", "summarize_commits", "Summarize commits", show=False),
    ]

    HINTS = "[ / ] previous / next commit · s Summarize commits · " + DiffReviewScreen.HINTS

    def __init__(
        self,
        title: str,
        commits: Sequence[ReviewCommit],
        changes: Sequence[FileChanges],
        seen: SeenFiles,
        view: Callable[[ReviewCommit, Sequence[FileChange]], None],
        *,
        summarize: Callable[[tuple[ReviewCommit, ...]], None],
        assessment: Callable[[tuple[str, ...], str], Assessment | str],
        position: ReviewPosition | None = None,
        config_changes: Sequence[str] = (),
    ) -> None:
        self.commits = tuple(commits)
        self.commit_ids = tuple(commit.commit for commit in commits)
        self.summarize = summarize
        self.assessment = assessment
        self.priority_files: frozenset[str] = frozenset()
        self.changes = changes
        self.commit_index = 0
        if position is not None:
            index = next(
                (i for i, commit in enumerate(commits) if commit.commit == position.commit), None
            )
            if index is None:
                position = None
            else:
                self.commit_index = index
        super().__init__(
            title,
            changes[self.commit_index],
            seen,
            lambda files: view(self.current_commit, files),
            position=position,
            config_changes=config_changes,
        )

    @property
    def position(self) -> ReviewPosition:
        return ReviewPosition(self.current_commit.commit, self.current_row or 0)

    @property
    def current_commit(self) -> ReviewCommit:
        return self.commits[self.commit_index]

    def compose(self) -> ComposeResult:
        result = Static("", id="review-assessment", markup=False)
        result.border_title = "Commit summary"
        result.display = False
        yield result
        yield Static("", id="review-commit")
        yield from super().compose()

    def _title(self) -> None:
        super()._title()
        commit = self.current_commit
        title = Text(f"commit {self.commit_index + 1}/{len(self.commits)}  ", style="bold")
        title.append(commit.commit[:12], style="cyan")
        title.append(f"  {commit.subject or '(no description set)'}", style="")
        self.query_one("#review-commit", Static).update(title)
        self.refresh_assessment()

    def action_summarize_commits(self) -> None:
        self.summarize(self.commits)

    def _file_cell(self, change: FileChange) -> Text:
        cell = super()._file_cell(change)
        if change.path in self.priority_files:
            return Text.assemble(("Priority  ", "bold yellow"), cell)
        return cell

    def refresh_assessment(self) -> None:
        widget = self.query_one("#review-assessment", Static)
        result = self.assessment(self.commit_ids, self.current_commit.commit)
        widget.display = bool(result)
        if isinstance(result, Assessment):
            harmful = "Y" if result.harmful else "N"
            complexity_style = {"L": "green", "M": "yellow", "H": "red"}[result.complexity]
            display = Text(result.summary + "\n")
            display.append(f"Complexity {result.complexity}", style=f"bold {complexity_style}")
            display.append(" · ")
            display.append(
                f"Potentially harmful {harmful}", style="bold red" if result.harmful else "green"
            )
            if result.harmful:
                display.append(f" · {result.harm_reason}")
            widget.update(display)
        else:
            widget.update(Text(result, style="dim"))

        priorities = result.priority_files if isinstance(result, Assessment) else frozenset()
        if priorities != self.priority_files:
            changed = self.priority_files ^ priorities
            self.priority_files = priorities
            table = self.query_one(DataTable)
            for row, change in enumerate(self.files):
                if change.path in changed:
                    table.update_cell(str(row), "file", self._file_cell(change), update_width=True)

    def action_commit(self, step: int) -> None:
        index = min(max(self.commit_index + step, 0), len(self.commits) - 1)
        if index == self.commit_index:
            return
        self.commit_index = index
        self.files = self.changes[index].files
        self.seen = self.seen_files.seen() & {f.key for f in self.files}
        table = self.query_one(DataTable)
        self.priority_files = frozenset()
        for column in table.columns.values():
            column.content_width = column.label.cell_len
        table.clear()
        for row, change in enumerate(self.files):
            table.add_row(*self._cells(change), key=str(row))
        table.move_cursor(row=0, animate=False)
        self._title()
