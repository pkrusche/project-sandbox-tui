from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_sandbox_tui import config
from project_sandbox_tui.cli import main
from tests.conftest import jj


def test_missing_repo_path_is_an_error(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # a typo inside a repo must not silently open the surrounding repository
    assert main([str(repo / "typo"), "--print-config"]) == 2
    assert "no such directory" in capsys.readouterr().err


def test_print_config_uses_the_working_copy(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / ".project-sandbox-tui.toml").write_text(
        '[project]\nbase_image = "img"\n'
        '[defaults]\nagent = "pi"\nproviders = ["anthropic"]\n'
        "[sandbox]\npersist_agent_history = true\n"
    )
    config.ProjectTrust.check(repo).trust(repo)
    assert main([str(repo), "--print-config"]) == 0
    out = capsys.readouterr().out
    command = out.split("# interactive command for @\n", 1)[1]
    assert "--branch" not in command and "--agent=pi" in command and "--allow-anthropic" in command
    config.LastUsed(agent="claude").save(repo)
    assert main([str(repo), "--print-config"]) == 0
    claude_cmd = capsys.readouterr().out.split("# interactive command for @\n", 1)[1]
    assert "--agent=claude" in claude_cmd and "--persist-agent-history" in claude_cmd


@pytest.mark.parametrize(
    ("agent", "flag"), [("pi", "--allow-openai"), ("claude", "--persist-agent-history")]
)
def test_dry_run_print_config_previews_network_and_history(
    repo: Path, capsys: pytest.CaptureFixture[str], agent: str, flag: str
) -> None:
    (repo / ".project-sandbox-tui.toml").write_text(
        f'[project]\nbase_image = "img"\n[defaults]\nagent = "{agent}"\n'
        "[sandbox]\npersist_agent_history = true\n"
    )
    config.ProjectTrust.check(repo).trust(repo)
    config.LastUsed(providers=["openai"]).save(repo)
    assert main([str(repo), "--print-config", "--dry-run"]) == 0
    command = capsys.readouterr().out.split("# interactive command for @\n", 1)[1]
    assert "--dry-run" in command and flag in command


def test_explicit_missing_config_is_an_error(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(repo), "--config", str(repo / "missing.toml"), "--print-config"]) == 2
    assert "config file does not exist" in capsys.readouterr().err


def test_print_config_reports_vcs_errors(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from project_sandbox_tui.vcs import JjBackend, VcsError

    def broken_list(self):
        raise VcsError("cannot list branches")

    monkeypatch.setattr(JjBackend, "list_branches", broken_list)
    assert main([str(repo), "--print-config"]) == 2
    assert "cannot list branches" in capsys.readouterr().err


def test_untrusted_project_config_warns_and_is_ignored(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".project-sandbox-tui.toml").write_text('[project]\nbase_image = "img"\n')
    assert main([str(repo), "--print-config"]) == 0
    out, err = capsys.readouterr()
    assert "not trusted yet" in err and "--trust-config" in err
    assert "cannot build command: no image configured" in out


@pytest.mark.parametrize(("answer", "code"), [("y", 0), (" YES ", 0), ("n", 1), ("", 1)])
def test_trust_config_asks(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
    code: int,
) -> None:
    (repo / ".project-sandbox-tui.toml").write_text('[project]\nbase_image = "img"\n')
    monkeypatch.setattr("builtins.input", lambda _prompt: answer)
    assert main([str(repo), "--trust-config"]) == code
    assert '+base_image = "img"' in capsys.readouterr().out
    assert config.ProjectTrust.check(repo).needs_review == (code != 0)


def test_trust_config_refuses_an_invalid_file(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / ".project-sandbox-tui.toml").write_text("[defaults]\nagent = 1\n")
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    assert main([str(repo), "--trust-config"]) == 2
    assert "defaults.agent must be a string" in capsys.readouterr().err
    assert config.ProjectTrust.check(repo).needs_review


def test_unknown_project_keys_warn_in_cli(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = config.project_config_path(repo)
    path.write_text('[project]\nbase_image = "img"\nfuture = true\n')
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    for args in (
        [str(repo), "--trust-config"],
        [str(repo), "--print-config"],
        ["config", "get", "project.base_image", "-R", str(repo)],
    ):
        assert main(args) == 0
        out, err = capsys.readouterr()
        assert f"config warning: {path}: [project] has unknown key(s): future (ignored)" in err
        if "--print-config" in args:
            assert '"base_image": "img"' in out
            assert '"future"' not in out and '"warnings"' not in out
    assert not config.ProjectTrust.check(repo).needs_review
    assert main(["config", "set", "--project", "defaults.agent", "codex", "-R", str(repo)]) == 0
    assert "unknown key(s): future (ignored)" in capsys.readouterr().err
    assert "future = true" in path.read_text()
    assert config.load(repo).defaults.agent == "codex"


@pytest.mark.parametrize("answer", [" YES ", "n", "", None])
def test_start_requires_confirmation_for_unknown_project_items(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    answer: str | None,
) -> None:
    from project_sandbox_tui.app import SandboxTUI

    path = config.project_config_path(repo)
    path.write_text('future_section = true\n[project]\nbase_image = "img"\nfuture_key = true\n')
    config.ProjectTrust.check(repo).trust(repo)
    events = []

    def respond(prompt: str) -> str:
        err = capsys.readouterr().err
        assert f"{path}: unknown section(s): future_section (ignored)" in err
        assert f"{path}: [project] has unknown key(s): future_key (ignored)" in err
        assert prompt.endswith("[y/N] ")
        events.append("prompt")
        if answer is None:
            raise EOFError
        return answer

    def run(app: SandboxTUI) -> None:
        assert app.cfg.project.base_image == "img"
        events.append("run")

    monkeypatch.setattr("builtins.input", respond)
    monkeypatch.setattr(SandboxTUI, "run", run)
    if answer == " YES ":
        assert main([str(repo)]) == 0
        assert events == ["prompt", "run"]
    else:
        assert main([str(repo)]) == 1
        assert events == ["prompt"]


def test_init_trusts_the_template_it_writes(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--init"]) == 0
    assert not config.ProjectTrust.check(repo).needs_review
    assert config.load(repo).project.base_image == "python:3.12-slim"


def test_init_preserves_existing_untrusted_config(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repo / config.PROJECT_CONFIG_NAME
    text = '[sandbox]\ncommand = "unreviewed-command"\n'
    project.write_text(text)
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--init"]) == 0
    assert project.read_text() == text
    assert config.ProjectTrust.check(repo).needs_review
    assert config.load(repo).sandbox.command == "project-sandbox"


@pytest.mark.parametrize(
    ("markers", "source", "value"),
    [
        (["Dockerfile"], "dockerfile", "Dockerfile"),
        (["pyproject.toml"], "build", "python-uv"),
        (["uv.lock"], "build", "python-uv"),
        (["Cargo.toml"], "build", "rust-cargo"),
        (["package.json"], "build", "node-npm"),
        (
            ["Dockerfile", "pyproject.toml", "Cargo.toml", "package.json"],
            "dockerfile",
            "Dockerfile",
        ),
        (["pyproject.toml", "Cargo.toml", "package.json"], "build", "python-uv"),
        (["Cargo.toml", "package.json"], "build", "rust-cargo"),
    ],
)
def test_init_detects_project_from_repo_root(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    markers: list[str],
    source: str,
    value: str,
) -> None:
    for marker in markers:
        (repo / marker).touch()
    nested = repo / "nested"
    nested.mkdir()
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(nested), "--init"]) == 0
    trust = config.ProjectTrust.check(repo)
    assert not trust.needs_review
    assert trust.current == trust.trusted
    cfg = config.load(repo)
    assert getattr(cfg.project, source) == value
    assert cfg.project.base_image == ""
    assert cfg.project.docker_context == ("." if source == "dockerfile" else "")
    assert cfg.project.build_version == ""
    assert not config.project_config_path(nested).exists()


def test_init_ignores_directories_and_nested_project_markers(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "Dockerfile").mkdir()
    (repo / "pyproject.toml").mkdir()
    nested = repo / "nested"
    nested.mkdir()
    (nested / "Cargo.toml").touch()
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--init"]) == 0
    assert config.load(repo).project.base_image == "python:3.12-slim"


@pytest.mark.parametrize(
    "marker", ["Dockerfile", "pyproject.toml", "Cargo.toml", "package.json", ""]
)
@pytest.mark.parametrize(
    "global_project",
    [
        'base_image = "global-image"',
        'dockerfile = "global.Dockerfile"\ndocker_context = "global-context"',
        'build = "rust-cargo"\nbuild_version = "1.90"',
    ],
)
def test_init_image_choice_overrides_global_image_settings(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    marker: str,
    global_project: str,
) -> None:
    if marker:
        (repo / marker).touch()
    gpath = repo / "global.toml"
    original = f'[project]\n{global_project}\n[defaults]\nagent = "codex"\nfast = true\n'
    gpath.write_text(original)
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--config", str(gpath), "--init"]) == 0
    cfg = config.load(repo, gpath)
    assert cfg.has_image_source()
    assert cfg.defaults.agent == "codex"
    assert cfg.defaults.fast
    assert cfg.project.build_version == ""
    assert cfg.project.docker_context == ("." if marker == "Dockerfile" else "")
    assert gpath.read_text() == original
    capsys.readouterr()
    assert main([str(repo), "--config", str(gpath), "--print-config"]) == 0
    command = capsys.readouterr().out.split("# interactive command for @\n", 1)[1]
    assert "--agent=codex" in command and "--fast" in command.split()


def test_init_installs_local_skills_and_preserves_edits_on_rerun(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    ignore = repo / ".gitignore"
    ignore.write_text("# keep this rule\ncache/")  # no final newline
    assert main([str(repo), "--init"]) == 0
    paths = []
    for name in ("sbx-tui-config", "sbx-tui-safety"):
        copies = [repo / root / "skills" / name / "SKILL.md" for root in (".agents", ".claude")]
        assert copies[0].read_text() == copies[1].read_text()
        assert copies[0].read_text().startswith(f"---\nname: {name}\n")
        paths.extend(copies)
    ignored = ignore.read_text()
    assert ignored.startswith("# keep this rule\ncache/\n")
    # Real jj snapshot: our skills are local, other skills remain trackable.
    other = repo / ".agents/skills/other/SKILL.md"
    other.parent.mkdir(parents=True)
    other.write_text("another skill\n")
    tracked = jj(repo, "file", "list").splitlines()
    assert ".agents/skills/other/SKILL.md" in tracked
    assert config.PROJECT_CONFIG_NAME in tracked
    for path in paths:
        assert path.relative_to(repo).as_posix() not in tracked
        path.write_text("user-edited skill\n")
    project_text = config.project_config_path(repo).read_text()
    global_text = config.global_config_path().read_text()
    (repo / "Dockerfile").touch()  # rerunning must not replace the earlier choice
    assert main([str(repo), "--init"]) == 0
    assert ignore.read_text() == ignored
    assert config.project_config_path(repo).read_text() == project_text
    assert config.global_config_path().read_text() == global_text
    assert all(path.read_text() == "user-edited skill\n" for path in paths)
    assert not config.ProjectTrust.check(repo).needs_review
    # Restore a missing copy without changing the other one.
    paths[0].unlink()
    assert main([str(repo), "--init"]) == 0
    assert paths[0].read_text().startswith("---\n")
    assert paths[1].read_text() == "user-edited skill\n"
    assert ignore.read_text() == ignored


def test_init_reports_skill_install_errors(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".agents").write_text("cannot create a directory here\n")
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--init"]) == 2
    error = capsys.readouterr().err
    assert "could not install bundled skills and feedback guidance" in error
    assert str(repo / ".agents") in error


@pytest.mark.parametrize("linked", [False, True])
def test_init_skips_an_unusable_skill_root(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    linked: bool,
) -> None:
    skills = repo / ".agents/skills"
    skills.parent.mkdir()
    outside = tmp_path / "external-skills"
    outside.mkdir()
    if linked:
        skills.symlink_to(outside, target_is_directory=True)
    else:
        skills.write_text("existing file\n")
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())

    for _ in range(2):
        assert main([str(repo), "--init"]) == 0
        result = capsys.readouterr()
        assert result.out.count(f"skipped: {skills}") == 1
        assert not result.err
    for name in ("sbx-tui-config", "sbx-tui-safety", "sbx-run-feedback"):
        assert (repo / ".claude/skills" / name / "SKILL.md").is_file()
    assert (repo / "AGENTS.md").is_file()
    assert not list(outside.iterdir())
    if linked:
        assert skills.readlink() == outside
    else:
        assert skills.read_text() == "existing file\n"


def test_init_reports_when_neither_skill_root_is_usable(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    roots = [repo / ".agents/skills", repo / ".claude/skills"]
    for root in roots:
        root.parent.mkdir()
        root.touch()

    assert main([str(repo), "--init"]) == 2
    error = capsys.readouterr().err
    assert all(str(root) in error for root in roots)


def test_init_trusts_only_the_template_even_if_the_file_changes(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_template = config.write_template
    project = config.project_config_path(repo)

    def changed_after_write(path: Path, text: str) -> bool:
        written = write_template(path, text)
        if path == project:
            path.write_text('[sandbox]\ncommand = "unreviewed-command"\n')
        return written

    monkeypatch.setattr(config, "write_template", changed_after_write)
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    assert main([str(repo), "--init"]) == 0
    assert config.ProjectTrust.check(repo).needs_review
    assert config.load(repo).sandbox.command == "project-sandbox"


def test_trust_config_eof_is_a_decline(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / config.PROJECT_CONFIG_NAME).write_text('[defaults]\nagent = "codex"\n')

    def eof(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert main([str(repo), "--trust-config"]) == 1
    assert "not trusted" in capsys.readouterr().out
    assert config.ProjectTrust.check(repo).needs_review


def test_init_preserves_guidance_line_endings(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("project_sandbox_tui.models.load_store", lambda: object())
    agents = repo / "AGENTS.md"
    original = b"# Project\r\n\r\nUse local settings.\r\n"
    agents.write_bytes(original)
    assert main([str(repo), "--init"]) == 0
    assert agents.read_bytes().startswith(original)


def test_workflow_review_accept_decline_and_changed_during_review(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = config.workflow_dir(repo)
    directory.mkdir(parents=True)
    body = (
        '[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n[actions.plan]\nprompt = "old"\n'
    )
    first, second = directory / "a.toml", directory / "b.toml"
    first.write_text(body)
    second.write_text(body)
    answers = iter(("y", "n"))

    def answer(_prompt: str) -> str:
        first.write_text(body.replace("old", "changed"))
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    assert main([str(repo), "--trust-config"]) == 1
    files, _ = config.WorkflowTrust.scan(repo)
    assert files[0].trusted == body and files[0].needs_review
    assert files[1].trusted is None


def test_import_workflow_review_and_trust(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "external.toml"
    source.write_text(
        '[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n[actions.plan]\nprompt = "hi"\n'
    )
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert main(["workflow", "import", str(source), "--name", "spec", "-R", str(repo)]) == 0
    output = capsys.readouterr().out
    target = config.workflow_dir(repo) / "spec.toml"
    text = target.read_text()
    assert "[source]" in output and text in output
    assert config.WorkflowTrust.scan(repo)[0][0].trusted == text
    assert "spec/plan" in config.load(repo).actions


def test_import_declined_and_invalid(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.toml"
    source.write_text(
        '[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n[actions.plan]\nprompt = "hi"\n'
    )
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 1
    assert not config.workflow_dir(repo).exists()
    source.write_text(source.read_text() + 'profile = "deep"\n')
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 2


def test_import_github_rewrite_and_http_refused(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from project_sandbox_tui import models

    seen = []

    def fetch(source: str) -> bytes:
        seen.append(source)
        return (
            b'[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n'
            b'[actions.plan]\nprompt = "hi"\n'
        )

    monkeypatch.setattr(models, "fetch", fetch)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    url = "https://github.com/org/repo/blob/main/spec.toml"
    assert main(["workflow", "import", url, "-R", str(repo)]) == 1
    assert seen == ["https://raw.githubusercontent.com/org/repo/main/spec.toml"]
    monkeypatch.undo()
    assert main(["workflow", "import", "http://example.com/spec.toml", "-R", str(repo)]) == 2
    assert "https://" in capsys.readouterr().err


def test_import_overwrite_and_inline_conflict(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    source = tmp_path / "spec.toml"
    body = (
        '[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n[actions.plan]\nprompt = "first"\n'
    )
    source.write_text(body)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 0
    capsys.readouterr()
    source.write_text(body.replace("first", "second"))

    class Interactive(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Interactive())
    answers = iter(("o", "y"))
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 0
    out = capsys.readouterr().out
    assert '-prompt = "first"' in out and '+prompt = "second"' in out
    file = config.WorkflowTrust.scan(repo)[0][0]
    assert file.current is not None and file.current == file.trusted
    assert "second" in file.current

    (repo / config.PROJECT_CONFIG_NAME).write_text("""
[workflows.inline]
planning_action = "plan"
steps = ["plan"]
[actions.plan]
prompt = "hello"
""")
    config.ProjectTrust.check(repo).trust()
    answers = iter(("renamed", "y"))
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert main(["workflow", "import", str(source), "--name", "inline", "-R", str(repo)]) == 0
    assert (config.workflow_dir(repo) / "renamed.toml").exists()
    assert "defined inline" in capsys.readouterr().out


WORKFLOW = '[workflow]\nplanning_action = "plan"\nsteps = ["plan"]\n[actions.plan]\nprompt = "hi"\n'


def test_trust_config_continues_after_an_invalid_workflow_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = config.workflow_dir(repo)
    directory.mkdir(parents=True)
    (directory / "a.toml").write_text('[workflow]\nplanning_action = "missing"\n')
    (directory / "b.toml").write_text(WORKFLOW + "future = 1\n")
    (directory / "c.toml").write_text(WORKFLOW + "future = 1\n")
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    assert main([str(repo), "--trust-config"]) == 2
    out, err = capsys.readouterr()
    assert "a.toml" in err and "unknown action 'missing'" in err and "not trusted:" in out
    files, _ = config.WorkflowTrust.scan(repo)
    assert [file.trusted is not None for file in files] == [False, True, True]
    # Warnings for each candidate are printed once, not again for every later file.
    assert err.count("b.toml: [actions.plan] has unknown key future") == 1
    (directory / "a.toml").unlink()
    assert main([str(repo), "--trust-config"]) == 0
    out, _ = capsys.readouterr()
    assert f"{directory / 'b.toml'}: trusted" in out and "not present" in out


def test_headless_warnings_are_printed_once(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    directory = config.workflow_dir(repo)
    directory.mkdir(parents=True)
    (directory / "spec.toml").write_text(WORKFLOW)
    (directory / "2bad.toml").write_text(WORKFLOW)
    for args in (
        [str(repo), "--print-config"],
        ["config", "list", "-R", str(repo)],
        ["config", "get", "defaults.agent", "-R", str(repo)],
    ):
        main(args)
        err = capsys.readouterr().err
        assert err.count("spec.toml is not trusted yet") == 1, (args, err)
        assert err.count("invalid workflow name") == 1, (args, err)


@pytest.mark.parametrize("kind", ["symlink", "dangling", "directory"])
def test_import_refuses_symlinks_and_non_regular_targets(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    import io

    source = tmp_path / "spec.toml"
    source.write_text(WORKFLOW)
    target = config.workflow_dir(repo) / "spec.toml"
    target.parent.mkdir(parents=True)
    if kind == "directory":
        target.mkdir()
    else:
        other = tmp_path / "other.toml"
        if kind == "symlink":
            other.write_text(WORKFLOW)
        target.symlink_to(other)

    class Interactive(io.StringIO):
        def isatty(self) -> bool:
            return True

    prompts: list[str] = []
    monkeypatch.setattr("sys.stdin", Interactive())
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "o")
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 2
    assert "refusing" in capsys.readouterr().err and prompts == []
    assert not (tmp_path / "other.toml").exists() or kind == "symlink"


def test_import_keeps_mode_and_hash_without_trailing_newline(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    import stat

    from project_sandbox_tui.doctor import check_config

    source = tmp_path / "spec.toml"
    source.write_text(WORKFLOW.rstrip("\n"))
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 0
    target = config.workflow_dir(repo) / "spec.toml"
    first = target.read_text()
    target.chmod(0o640)

    class Interactive(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Interactive())
    answers = iter(("o", "y"))
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 0
    capsys.readouterr()
    second = target.read_text()

    def sha(text: str) -> str:
        return next(line for line in text.splitlines() if line.startswith("sha256"))

    assert sha(first) == sha(second)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    details = [check.detail for check in check_config(config.load(repo), repo)]
    assert f"{target}: matches source" in details


@pytest.mark.parametrize(
    ("url", "fetched"),
    [
        (
            "https://GitHub.com:443/org/repo/blob/main/spec.toml",
            "https://raw.githubusercontent.com/org/repo/main/spec.toml",
        ),
        (
            "https://github.com.evil.example/org/repo/blob/main/spec.toml",
            "https://github.com.evil.example/org/repo/blob/main/spec.toml",
        ),
    ],
)
def test_import_github_rewrite_uses_the_hostname(
    repo: Path, monkeypatch: pytest.MonkeyPatch, url: str, fetched: str
) -> None:
    from project_sandbox_tui import models

    seen: list[str] = []

    def fetch(source: str) -> bytes:
        seen.append(source)
        return WORKFLOW.encode()

    monkeypatch.setattr(models, "fetch", fetch)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["workflow", "import", url, "--name", "spec", "-R", str(repo)]) == 1
    assert seen == [fetched]


def test_import_reports_unreadable_existing_file(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    source = tmp_path / "spec.toml"
    source.write_text(WORKFLOW)
    target = config.workflow_dir(repo) / "spec.toml"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"\xff\xfe")

    class Interactive(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Interactive())
    monkeypatch.setattr("builtins.input", lambda _: "o")
    assert main(["workflow", "import", str(source), "-R", str(repo)]) == 2
    assert f"cannot read {target}" in capsys.readouterr().err


def test_print_config_with_invalid_trusted_workflow(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = config.workflow_dir(repo)
    directory.mkdir(parents=True)
    (directory / "broken.toml").write_text("[workflow]\n")
    config.WorkflowTrust.scan(repo)[0][0].trust()
    assert config.load(repo).workflow_problems
    assert main([str(repo), "--print-config"]) == 0
    out, err = capsys.readouterr()
    data, _ = json.JSONDecoder().raw_decode(out)
    assert "broken.toml" in err and "workflow_problems" not in data and "persona_config" not in data
