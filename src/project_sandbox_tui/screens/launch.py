"""Launch form: a provider and persona, a saved profile or custom settings, with
a per-job security level and unsupervised prompts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import Button, Input, Static, TextArea

from project_sandbox_tui import capabilities as caps_mod
from project_sandbox_tui import catalogue
from project_sandbox_tui import octopus as octopus_mod
from project_sandbox_tui.config import (
    CUSTOM,
    AgentProfile,
    Config,
    ConfigError,
    LastUsed,
    LaunchDefaults,
    ResolvedSetup,
    Selection,
    StepChoice,
    profile_history,
    remembered_selection,
    resolve_selection,
)
from project_sandbox_tui.history import PromptHistory
from project_sandbox_tui.sandbox import LaunchSpec, Mode, validate_launch_target
from project_sandbox_tui.screens.agent import CUSTOM_MODEL as CUSTOM_MODEL
from project_sandbox_tui.screens.agent import AgentControls
from project_sandbox_tui.screens.history import HistorySearchScreen
from project_sandbox_tui.screens.selection import (
    LEVEL_OPTIONS,
    PERSONA_SETUP,
    app_capabilities,
    describe_level,
    level_labels,
    provider_labels,
    show_level,
)
from project_sandbox_tui.vcs import session_target_error, validate_branch_name
from project_sandbox_tui.widgets import CycleField, KeyHints, PromptArea, modifier_key


@dataclass
class OctopusSetup:
    """Extra launch-form state for integrating several branches (see octopus.py)."""

    inputs: list[str]  # merge / stacking order
    existing: set[str]  # branch names, for validating the result name
    default_base: str
    templates: dict[str, str]  # operation -> prompt template


class LaunchScreen(ModalScreen[LaunchSpec | None]):
    DEFAULT_CSS = """
    LaunchScreen { align: center middle; }
    /* A stable gutter: a scrollbar that appeared in a short terminal would narrow
       the form, wrap its hints and so never go away again once it grew back. */
    LaunchScreen > Vertical {
        width: 90; max-width: 100%; height: auto; max-height: 100%; overflow-y: auto;
        scrollbar-gutter: stable; scrollbar-size-vertical: 1;
        background: $panel; padding: 1 1 1 2; border: none;
    }
    LaunchScreen .title { text-style: bold; margin-bottom: 1; }
    LaunchScreen Input, LaunchScreen Input:focus {
        border: none; height: 1; padding: 0 1; margin: 0;
    }
    LaunchScreen Input { background: $panel; }
    LaunchScreen Input:focus { background: $boost; }
    LaunchScreen .row-label { color: $text-muted; height: 1; padding: 0 1; margin-top: 1; }
    LaunchScreen .field { height: 1; }
    LaunchScreen .field-label { width: 12; color: $text-muted; padding: 0 0 0 1; }
    LaunchScreen .field Input { width: 1fr; padding: 0; }
    LaunchScreen .field-value { width: 1fr; height: 1; }
    LaunchScreen TextArea { height: 6; border: none; margin: 0; }
    LaunchScreen TextArea:focus { background: $boost; border: none; }
    LaunchScreen PromptArea > .text-area--suggestion { color: $text-disabled; text-style: italic; }
    LaunchScreen .inputs { color: $text-muted; padding: 0 1; margin-bottom: 1; }
    LaunchScreen .prompt-hint { color: $text-disabled; height: auto; padding: 0 1; }
    LaunchScreen #blocked-guidance { height: auto; max-height: 8; margin-bottom: 1; }
    LaunchScreen #command-scroll {
        height: 3; margin-top: 1; scrollbar-gutter: stable; scrollbar-size-vertical: 1;
    }
    LaunchScreen .preview { color: $text-muted; height: auto; }
    LaunchScreen .hint { color: $text-disabled; margin-top: 1; }
    LaunchScreen #launch-row { height: auto; margin-top: 1; }
    LaunchScreen #launch-row .hint { width: 1fr; margin-top: 0; }
    """

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        Binding("ctrl+enter", "launch", "launch", show=False, priority=True),
        # ctrl+enter is indistinguishable from enter in many terminals (iOS, Blink)
        Binding("ctrl+s", "launch", "launch", show=False, priority=True),
    ]

    def __init__(
        self,
        branch: str,
        mode: Mode,
        cfg: Config,
        last: LastUsed,
        defaults: LaunchDefaults,
        preview: Callable[[LaunchSpec], str],
        prompt_text: str = "",
        *,
        branch_label: str | None = None,
        prompt_history: PromptHistory | None = None,
        opens_in: str = "",
        branches: list[str] | None = None,
        octopus: OctopusSetup | None = None,
        draft: str = "",
        submit_label: str = "launch",
        fixed_branch: bool = False,
        new_branch_only: bool = False,
        initial_level: int | None = None,
        save: Callable[[LaunchSpec], str | None] | None = None,
        blocked_guidance: str = "",
        heading: str = "",
        render_prompt: Callable[[str], str] | None = None,
        saved_spec: LaunchSpec | None = None,
    ) -> None:
        """``draft``: a prompt typed earlier but not launched; shown instead of ``prompt_text``.

        ``heading`` replaces the title's description of the run. ``render_prompt``
        generates the prompt for the bookmark field's value: the prompt follows
        that field until the user edits it.
        """
        super().__init__()
        self.heading = heading
        self.render_prompt = render_prompt
        self.branch = branch
        self.submit_label = submit_label
        self.fixed_branch = fixed_branch
        self.new_branch_only = new_branch_only
        self.initial_level = initial_level
        self.saved_spec = saved_spec
        self.save = save
        self.blocked_guidance = blocked_guidance
        self.mode = mode
        self.cfg = cfg
        self.last = last
        self.defaults = defaults
        initial = remembered_selection(cfg, last)
        self.initial_profile = initial.profile if initial.kind == "profile" else ""
        self.initial_setup = (
            PERSONA_SETUP if initial.kind == "persona" else self.initial_profile or "custom"
        )
        self.initial_persona = initial.persona or catalogue.IMPLEMENTER
        self.preview_fn = preview
        self.initial_prompt = draft or prompt_text
        self._baseline_prompt = prompt_text  # what the prompt shows without edits
        # On dismissal: the edited prompt to keep for next time, "" for none (background only).
        self.draft: str | None = None
        self.branch_label = branch_label or branch
        self.prompt_history = prompt_history
        self.opens_in = opens_in
        self.branches = branches or [branch]
        self.octopus = octopus
        self._auto_prompt = ""  # last template-rendered prompt (octopus only)
        self._auto_result = ""  # last generated result name (octopus only)
        if octopus is not None:
            self.branch = octopus_mod.default_result_name("merge", octopus.inputs)
            self._auto_result = self.branch
            self._auto_prompt = self._render_template("merge", self.branch, octopus.default_base)
            self.initial_prompt = draft or self._auto_prompt
        elif render_prompt is not None:
            self._auto_prompt = render_prompt(branch)
            self._baseline_prompt = self._auto_prompt
            self.initial_prompt = draft or self._auto_prompt

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self._title(), classes="title", id="title")
            if self.blocked_guidance:
                with VerticalScroll(id="blocked-guidance"):
                    yield Static(
                        Text(
                            f"{self.blocked_guidance}\n\n"
                            "In the session, ask the agent to read blocked_guidance from "
                            "/run/sbx-feedback/context.json, or describe the blocker yourself."
                        )
                    )
            if self.octopus is not None:
                yield Static(
                    Text("inputs   " + " → ".join(self.octopus.inputs), overflow="ellipsis"),
                    classes="inputs",
                )
                yield CycleField("action", octopus_mod.OPERATIONS, "merge", id="operation")
                with Horizontal(classes="field"):
                    yield Static("bookmark", classes="field-label")
                    yield Input(value=self.branch, select_on_focus=False, id="result")
                with Horizontal(classes="field"):
                    yield Static("base", classes="field-label")
                    yield Input(
                        value=self.octopus.default_base,
                        placeholder="rebase onto (rebase only)",
                        select_on_focus=False,
                        id="base",
                    )
            else:
                with Horizontal(classes="field"):
                    yield Static("bookmark", classes="field-label")
                    yield Input(
                        value=self.branch,
                        placeholder="select a bookmark, or enter a new name",
                        suggester=SuggestFromList(
                            [b for b in self.branches if not self._target_error(b)],
                            case_sensitive=True,
                        ),
                        select_on_focus=False,
                        id="branch",
                        disabled=self.fixed_branch,
                    )
                with Horizontal(classes="field"):
                    yield Static("base", classes="field-label")
                    yield Static(
                        Text(self.branch_label, overflow="ellipsis"),
                        classes="field-value",
                        id="start-branch",
                    )
                yield Static("", classes="prompt-hint", id="branch-hint")
            yield CycleField(
                "setup",
                [PERSONA_SETUP, *self.cfg.profiles, "custom"],
                self.initial_setup,
                labels={PERSONA_SETUP: "persona"},
                id="profile",
            )
            caps = self._caps()
            persona_mode = self.initial_setup == PERSONA_SETUP
            provider = CycleField(
                "provider",
                [row.id for row in catalogue.offered_rows(self.cfg)],
                caps_mod.default_provider(self.cfg, self.last, caps),
                labels=provider_labels(self.cfg, caps, self._tier(self.initial_persona)),
                id="provider",
            )
            provider.display = persona_mode
            yield provider
            persona = CycleField(
                "persona",
                catalogue.offered_personas(self.cfg.personas),
                self.initial_persona,
                id="persona",
            )
            persona.display = persona_mode
            yield persona
            yield Static("", classes="prompt-hint", id="profile-hint")
            controls = AgentControls(
                self.cfg, self.last, self.defaults, extra_args=self.last.extra_args
            )
            controls.display = self.initial_setup == "custom"
            yield controls
            level = CycleField(
                "level", LEVEL_OPTIONS, labels=level_labels(self.cfg, caps), id="level"
            )
            level.display = False  # until the selection's starting level is known
            yield level
            yield Static("", classes="prompt-hint", id="level-hint")
            if self.mode == "background":
                with Horizontal(classes="field"):
                    yield Static("timeout", classes="field-label")
                    yield Input(
                        value=str(self.defaults.timeout or ""),
                        restrict=r"[0-9]*",
                        placeholder="none (seconds)",
                        select_on_focus=False,
                        id="timeout",
                    )
                yield Static("prompt", classes="row-label")
                yield PromptArea(
                    self.initial_prompt, prompt_history=self.prompt_history, id="prompt"
                )
                yield Static("", id="prompt-hint", classes="prompt-hint")
            with VerticalScroll(id="command-scroll"):
                yield Static("", classes="preview", id="preview")
            keys = "tab/j/k fields · h/l change · enter launch · esc cancel"
            if self.mode == "background":
                keys = f"tab fields · h/l change · ctrl+s {self.submit_label} · esc cancel"
            self.default_hint = keys
            if self.mode == "background":
                with Horizontal(id="launch-row"):
                    yield Static(KeyHints(keys), classes="hint", id="launch-hint")
                    yield Button(self.submit_label, variant="primary", compact=True, id="launch")
            else:
                yield Static(KeyHints(keys), classes="hint", id="launch-hint")

    def on_key(self, event: events.Key) -> None:
        modifier = modifier_key(event.key)
        hint = self.default_hint
        if modifier:
            if modifier == "ctrl":
                hint = f"ctrl+s / ctrl+enter {self.submit_label}"
                if isinstance(self.focused, PromptArea):
                    hint += " · ctrl+p/n history · ctrl+r search · ctrl+f complete · ctrl+l clear"
            elif modifier == "shift":
                hint = "shift+tab previous field"
            else:
                hint = f"{modifier}: no form shortcuts"
            event.stop()
        self.query_one("#launch-hint", Static).update(KeyHints(hint))

    def _title(self) -> Text:
        what = "interactive session" if self.mode == "interactive" else "unsupervised run"
        if self.submit_label != "launch":
            what = f"{self.submit_label} · unsupervised task"
        title = Text(self.heading or what)
        if self.octopus is not None:
            op = self._value("#operation", "merge") or "merge"
            title.append(f" · {op} {len(self.octopus.inputs)} bookmarks into ")
            title.append(self._value("#result", self.branch) or "…", style="bold")
        if self.opens_in:
            title.append(f"  · {self.opens_in}", style="dim")
        return title

    def _value(self, selector: str, default: str) -> str:
        """Current value of an Input / CycleField, or ``default`` before mount."""
        try:
            widget = self.query_one(selector)
        except Exception:
            return default
        if isinstance(widget, (Input, CycleField)):
            return widget.value.strip()
        return default

    def _render_template(self, operation: str, result: str, base: str) -> str:
        assert self.octopus is not None
        plan = octopus_mod.OctopusPlan(
            "rebase" if operation == "rebase" else "merge",
            self.octopus.inputs,
            result,
            base if operation == "rebase" else "",
        )
        agent = self._agent()
        if agent == "bash":
            return octopus_mod.bash_prompt(plan, self.octopus.existing)
        return octopus_mod.render_prompt(self.octopus.templates[operation], plan)

    def _octopus_changed(self) -> None:
        """Keep title, default result name and (untouched) prompt in step."""
        if self.octopus is None:
            return
        op = self._value("#operation", "merge")
        result_input = self.query_one("#result", Input)
        if result_input.value == self._auto_result:  # not typed by the user
            fresh_name = octopus_mod.default_result_name(op, self.octopus.inputs)
            if fresh_name != result_input.value:
                self._auto_result = fresh_name
                result_input.value = fresh_name  # posts Changed, which lands back here
                return
        self.query_one("#title", Static).update(self._title())
        if self.mode != "background":
            return
        area = self.query_one("#prompt", PromptArea)
        if area.text == self._auto_prompt:  # the user has not edited it
            fresh = self._render_template(op, self._value("#result", ""), self._value("#base", ""))
            if fresh != area.text:
                self._auto_prompt = fresh
                area.replace_text(fresh)

    def on_mount(self) -> None:
        target = "#prompt" if self.mode == "background" else "#profile"
        self.query_one(target).focus()
        self._profile_changed()
        self._reset_level(self.initial_level)
        self._update_preview()
        self._update_prompt_hint()
        self._update_branch_hint()

    @on(Input.Changed, "#branch")
    def _update_branch_hint(self) -> None:
        """Say when the bookmark field names a bookmark that launching would create."""
        if self.octopus is not None:  # the result is always new; the title names it
            return
        name = self.query_one("#branch", Input).value.strip()
        self._follow_branch(name)
        hint = self.query_one("#branch-hint", Static)
        if error := self._target_error(name):
            hint.update(Text(error, "yellow"))
        elif name and name not in self.branches and not validate_branch_name(name):
            hint.update(Text(f"new bookmark {name}, created from {self.branch_label}", "yellow"))
        elif self.new_branch_only:
            hint.update(Text("enter a new bookmark name"))
        else:
            hint.update(KeyHints("existing name selects it · new name creates it from base"))

    def _follow_branch(self, name: str) -> None:
        """Regenerate an unedited ``render_prompt`` prompt for the bookmark field."""
        if self.render_prompt is None or self.mode != "background":
            return
        area = self.query_one("#prompt", PromptArea)
        if area.text != self._auto_prompt:  # edited, or a draft: keep it
            return
        fresh = self.render_prompt(name)
        if fresh != area.text:
            self._auto_prompt = self._baseline_prompt = fresh
            area.replace_text(fresh)

    def _update_prompt_hint(self) -> None:
        if self.mode != "background":
            return
        area = self.query_one("#prompt", PromptArea)
        count = len(self.prompt_history.entries) if self.prompt_history else 0
        if not count:
            hint = "no prompt history yet · ctrl+l clear"
        elif (pos := area.browse_position) is not None:
            hint = f"history {pos[0]}/{pos[1]} · ctrl+p older · ctrl+n newer · ctrl+r search"
        elif area.suggestion:
            hint = "→ or ctrl+f: complete from history · ctrl+p/n browse · ctrl+r search"
        else:
            hint = f"{count} prompts in history · ctrl+p/n browse · ctrl+r search · ctrl+l clear"
        self.query_one("#prompt-hint", Static).update(KeyHints(hint))

    # ------------------------------------------------------------ state

    def _caps(self) -> caps_mod.Capabilities:
        return app_capabilities(self)

    def _setup_value(self) -> str:
        try:
            return self.query_one("#profile", CycleField).value
        except Exception:
            return self.initial_setup

    def _persona_mode(self) -> bool:
        return self._setup_value() == PERSONA_SETUP

    def _selected_profile(self) -> str:
        name = self._setup_value()
        return name if name in self.cfg.profiles else ""

    def _tier(self, persona: str) -> str:
        found = self.cfg.personas.get(persona)
        return found.tier if found else ""

    def _level(self) -> int | None:
        try:
            field = self.query_one("#level", CycleField)
        except Exception:
            return None
        return int(field.value) if field.display else None

    def _selection(self, *, level: bool = True) -> Selection:
        if self._persona_mode():
            choice = StepChoice("persona", persona=self._value("#persona", self.initial_persona))
        elif name := self._selected_profile():
            choice = StepChoice("profile", name)
        else:
            choice = CUSTOM
        provider = self._value("#provider", "") if self._persona_mode() else ""
        return Selection(choice, provider, self._level() if level else None)

    def _resolved(self) -> ResolvedSetup:
        return resolve_selection(self.cfg, self.last, self._selection())

    def _agent(self) -> str:
        if self._persona_mode():
            return self._resolved().agent
        if name := self._selected_profile():
            return self.cfg.profiles[name].agent
        return self._value("#agent", self.defaults.agent)

    def _current_profile(self) -> AgentProfile:
        if self._persona_mode():
            setup = self._resolved()
            return AgentProfile(
                setup.agent,
                setup.model,
                setup.effort,
                setup.fast,
                [],
                setup.gateway,
                list(setup.providers),
                setup.persist_history,
            )
        if name := self._selected_profile():
            return self.cfg.profiles[name]
        controls = self.query_one(AgentControls)
        profile = controls.current_profile()
        if self.saved_spec is not None and profile.agent == self.saved_spec.agent:
            profile.persist_agent_history = self.saved_spec.persist_history
            if not controls.query_one("#providers", CycleField).display:
                profile.providers = list(self.saved_spec.providers)
        return profile

    def _reset_level(self, start: int | None = None) -> None:
        """Start the level field at the selection's level: levels are never remembered."""
        if start is None:
            start = resolve_selection(self.cfg, self.last, self._selection(level=False)).start_level
        field = self.query_one("#level", CycleField)
        with self.prevent(CycleField.Changed):
            field.display = start is not None
            if start is not None:
                field.value = str(start)
        self._level_changed()

    @on(CycleField.Changed, "#level")
    def _level_changed(self) -> None:
        field = self.query_one("#level", CycleField)
        hint = self.query_one("#level-hint", Static)
        hint.display = field.display
        level = self._level()
        show_level(field, self.cfg, level)
        if field.display:
            try:
                profile = self._current_profile()
            except ConfigError:
                hint.update(Text(describe_level(self.cfg, self._caps(), level, self._agent())))
            else:
                hint.update(
                    Text(
                        describe_level(
                            self.cfg,
                            self._caps(),
                            level,
                            profile.agent,
                            providers=tuple(profile.providers or ()),
                            gateway=profile.gateway,
                            extra_args=profile.extra_args,
                        )
                    )
                )
        self._update_preview()

    def capabilities_changed(self) -> None:
        """Relabel provider and level choices from a refreshed snapshot."""
        caps = self._caps()
        level = self.query_one("#level", CycleField)
        level.labels = level_labels(self.cfg, caps)
        level.refresh()
        self._relabel_providers()
        self._profile_changed()
        self._level_changed()

    def _relabel_providers(self) -> None:
        provider = self.query_one("#provider", CycleField)
        persona = self._value("#persona", self.initial_persona)
        provider.labels = provider_labels(self.cfg, self._caps(), self._tier(persona))
        provider.refresh()

    @on(CycleField.Changed, "#persona")
    def _persona_changed(self) -> None:
        self._relabel_providers()
        self._profile_changed()
        self._reset_level()

    @on(CycleField.Changed, "#provider")
    def _provider_changed(self) -> None:
        self._profile_changed()
        self._level_changed()

    def _persona_hint(self) -> Text:
        setup = self._resolved()
        if setup.problem:
            return Text(setup.problem, "red")
        text = Text(setup.label())
        row = catalogue.ROW_BY_ID.get(setup.provider)
        if row is not None:
            result = caps_mod.provider_availability(self.cfg, self._caps(), row)
            if result.available is False:
                text.append(f" · {row.label}: unavailable — {result.reason}", "yellow")
        return text

    @on(CycleField.Changed, "#profile")
    def _setup_changed(self) -> None:
        self._profile_changed()
        self._reset_level()

    def _profile_changed(self) -> None:
        name = self._selected_profile()
        persona_mode = self._persona_mode()
        self.query_one(AgentControls).display = not name and not persona_mode
        for selector in ("#provider", "#persona"):
            self.query_one(selector).display = persona_mode
        hint = self.query_one("#profile-hint", Static)
        hint.display = bool(name) or persona_mode
        if persona_mode:
            hint.update(self._persona_hint())
        elif name:
            profile = self.cfg.profiles[name]
            text = " / ".join(
                value
                for value in (
                    profile.agent,
                    profile.model,
                    profile.effort,
                    "fast" if profile.fast else "",
                    "gateway" if profile.gateway else "",
                )
                if value
            )
            status = self.query_one(AgentControls).agent_status(profile.agent)
            suffix = f" · {status}" if status else ""
            hint.update(Text(text + " · edit with :config-profiles" + suffix))
        self._octopus_changed()
        self._update_preview()

    def current_spec(self) -> LaunchSpec:
        timeout = 0
        if self.mode == "background":
            raw = self.query_one("#timeout", Input).value.strip()
            timeout = int(raw) if raw.isdigit() else 0
        prompt = self.query_one("#prompt", TextArea).text if self.mode == "background" else ""
        profile = self._current_profile()
        operation, base = "", ""
        inputs: list[str] = []
        if self.octopus is not None:
            operation = self._value("#operation", "merge")
            inputs = list(self.octopus.inputs)
            branch = self._value("#result", self.branch)
            base = self._value("#base", "") if operation == "rebase" else ""
        else:
            branch = self.query_one("#branch", Input).value.strip()
        return LaunchSpec(
            branch=branch,
            agent=profile.agent,
            model=profile.model if profile.agent != "bash" or profile.gateway else "",
            effort=profile.effort,
            mode=self.mode,
            prompt_text=prompt,
            timeout=timeout,
            operation=operation,
            inputs=inputs,
            base=base,
            fast=profile.fast,
            gateway=profile.gateway,
            extra_args=list(profile.extra_args),
            profile=self._selected_profile(),
            persona=self._value("#persona", "") if self._persona_mode() else "",
            provider=self._value("#provider", "") if self._persona_mode() else "",
            level=self._level(),
            providers=tuple(profile.providers or ()),
            persist_history=profile_history(self.cfg, profile),
        )

    def _update_preview(self) -> None:
        try:
            text = self.preview_fn(self.current_spec())
        except Exception as exc:  # preview must never break the form
            text = f"! {exc}"
        self.query_one("#preview", Static).update(Text(text))

    # ------------------------------------------------------------ events

    @on(CycleField.Changed, "#operation")
    @on(Input.Changed, "#result")
    @on(Input.Changed, "#base")
    def _octopus_field_changed(self) -> None:
        self._octopus_changed()

    @on(AgentControls.Changed)
    @on(Input.Changed)
    @on(TextArea.Changed)
    def _changed(self, event: object = None) -> None:
        if isinstance(event, AgentControls.Changed):
            self._level_changed()  # the hint's agent caveats follow the agent
        self._octopus_changed()
        self.query_one("#launch-hint", Static).update(KeyHints(self.default_hint))
        self._update_preview()
        # PromptArea updates its history state before Changed bubbles here.
        # A deferred refresh can run after the form has been dismissed.
        if isinstance(event, TextArea.Changed):
            self._update_prompt_hint()

    @on(PromptArea.SearchRequested)
    def _search_history(self, event: PromptArea.SearchRequested) -> None:
        if self.prompt_history is None:
            return
        area = event.area

        def chosen(prompt: str | None) -> None:
            if prompt is not None:
                area.replace_text(prompt)
            area.focus()

        self.app.push_screen(HistorySearchScreen(self.prompt_history, area.text), chosen)

    @on(Button.Pressed, "#launch")
    def _launch_pressed(self) -> None:
        self.action_launch()

    @on(Input.Submitted)
    def _submitted(self) -> None:
        self._enter()

    def key_enter(self, event: events.Key) -> None:
        # Inputs report Enter as Submitted; this covers the CycleFields.
        if isinstance(self.focused, CycleField):
            # Consume the key: left to bubble, it reaches the App after the form
            # is popped and fires the branch list's Enter binding (open log).
            event.stop()
            event.prevent_default()
            self._enter()

    def _enter(self) -> None:
        """Enter launches an interactive session; in the unsupervised form, where
        the prompt is the main field, it only moves on (ctrl+s launches)."""
        if self.mode == "interactive":
            self.action_launch()
        else:
            self.focus_next()

    def _target_error(self, name: str) -> str:
        names = self.octopus.existing if self.octopus is not None else self.branches
        if self.new_branch_only and name in names:
            return f"choose a new bookmark for the result: {name} already exists"
        return session_target_error(name, names, self.cfg.project.main_branch)

    def action_launch(self) -> None:
        target = self._value("#result" if self.octopus else "#branch", "")
        if error := self._target_error(target):
            self.notify(error, severity="warning")
            self.query_one("#result" if self.octopus else "#branch").focus()
            return
        if self.octopus is not None:
            operation = self._value("#operation", "merge")
            plan = octopus_mod.OctopusPlan(
                "rebase" if operation == "rebase" else "merge",
                list(self.octopus.inputs),
                self._value("#result", ""),
                self._value("#base", "") if operation == "rebase" else "",
            )
            try:
                octopus_mod.validate(plan, self.octopus.existing)
            except octopus_mod.OctopusError as exc:
                self.notify(str(exc), severity="warning")
                self.query_one("#base" if "base" in str(exc) else "#result").focus()
                return
        else:
            branch = self.query_one("#branch", Input).value.strip()
            if branch not in self.branches and (error := validate_branch_name(branch)):
                self.notify(error, severity="warning")
                self.query_one("#branch").focus()
                return
        if self._persona_mode() and (problem := self._resolved().problem):
            self.notify(problem, severity="warning")
            self.query_one("#provider").focus()
            return
        if problems := caps_mod.level_problems(self._caps(), self.cfg, self._level()):
            self.notify("; ".join(problems), severity="warning")
            self.query_one("#level").focus()
            return
        try:
            spec = self.current_spec()
            validate_launch_target(self.cfg, spec)
        except ConfigError as exc:
            self.notify(str(exc), severity="warning")
            self.query_one("#extra-args").focus()
            return
        if spec.gateway and not self.cfg.network.agent_proxy:
            self.notify("the agent gateway requires network.agent_proxy", severity="warning")
            return
        if spec.gateway and not spec.model:
            self.notify(
                "the agent gateway requires a model: choose one of the gateway's models",
                severity="warning",
            )
            if not self._selected_profile() and not self._persona_mode():
                custom = self.query_one("#custom-model-row").display
                self.query_one("#custom-model" if custom else "#model").focus()
            return
        if any(ch.isspace() for ch in spec.model):
            self.notify(f"invalid model name: {spec.model!r}", severity="warning")
            if not self._selected_profile() and not self._persona_mode():
                custom = self.query_one("#custom-model-row").display
                self.query_one("#custom-model" if custom else "#model").focus()
            return
        if spec.mode == "background" and not spec.prompt_text.strip():
            self.notify("an unsupervised run needs a prompt", severity="warning")
            self.query_one("#prompt").focus()
            return
        if self.save is not None and (error := self.save(spec)):
            self.notify(error, severity="error")
            return  # keep the edited prompt visible if persistence or a concurrent edit fails
        self._keep_draft()  # until the launch has started
        self.dismiss(spec)

    def action_cancel(self) -> None:
        self._keep_draft()
        self.dismiss(None)

    def _keep_draft(self) -> None:
        if self.mode != "background":
            return
        text = self.query_one("#prompt", PromptArea).text
        baseline = self._auto_prompt if self.octopus is not None else self._baseline_prompt
        self.draft = text if text.strip() and text != baseline else ""
