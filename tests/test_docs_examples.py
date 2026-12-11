"""The TOML examples in the configuration docs load as documented."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from project_sandbox_tui import config as c

DOCS = Path(__file__).resolve().parents[1] / "docs"


def section(doc: str, heading: str) -> str:
    """The text under ``heading`` up to the next heading of the same or a higher level."""
    level = len(heading.split(" ", 1)[0])
    lines = (DOCS / doc).read_text().splitlines(keepends=True)
    start = lines.index(f"{heading}\n")
    out, in_code = [], False
    for line in lines[start + 1 :]:
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and (match := re.match(r"(#+) ", line)) and len(match[1]) <= level:
            break
        out.append(line)
    return "".join(out)


def toml_blocks(text: str) -> list[str]:
    return re.findall(r"```toml\n(.*?)```", text, re.S)


def load_pair(tmp_path: Path, global_text: str, project_text: str) -> c.Config:
    tmp_path.mkdir(parents=True, exist_ok=True)
    global_path = tmp_path / "config.toml"
    global_path.write_text(global_text)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / c.PROJECT_CONFIG_NAME).write_text(project_text)
    c.ProjectTrust.check(repo).trust(repo)
    return c.load(repo, global_path)


def test_catalogue_and_personas_example(tmp_path: Path) -> None:
    (block,) = toml_blocks(section("configuration.md", "## Model catalogue and personas"))
    cfg = load_pair(tmp_path, block, "")
    assert cfg.catalogue.default_provider == "claude-code"
    assert cfg.catalogue.models["gateway-anthropic"] == {"high": "claude-opus-5", "frontier": ""}
    assert cfg.personas["reviewer"].tier == "frontier"
    assert cfg.personas["triage"].level == 3


def test_security_levels_example(tmp_path: Path) -> None:
    firewall, block = toml_blocks(section("configuration.md", "## Security levels"))
    firewall_cfg = load_pair(tmp_path / "firewall", "", firewall)
    assert firewall_cfg.security.level == 2
    assert firewall_cfg.profiles["pi"].providers == ["anthropic"]
    assert firewall_cfg.network.allow_destinations == ["db.example.org:5432"]
    project, global_text = block.split("# ~/.config/project-sandbox-tui/config.toml")
    cfg = load_pair(tmp_path, global_text, project)
    assert (cfg.security.level, cfg.security.egress) == (4, "sidecar")
    assert cfg.network.build_proxy == "http://proxy.example:3128"
    with pytest.raises(c.ConfigError, match="network.internet_proxy"):
        load_pair(
            tmp_path / "swapped", "", project + global_text.replace("[security]\negress", "[x]\ny")
        )


def test_commit_review_example(tmp_path: Path) -> None:
    (block,) = toml_blocks(section("configuration.md", "## Commit review"))
    assert load_pair(tmp_path, block, "").commit_review.provider == "claude-code"


def test_agent_action_examples(tmp_path: Path) -> None:
    blocks = toml_blocks(section("configuration.md", "## Agent actions"))
    profiles = '[profiles."Deep review"]\nagent = "codex"\n'
    for index, block in enumerate(blocks):
        load_pair(tmp_path / str(index), profiles + block, "")


def test_settings_reference_example(tmp_path: Path) -> None:
    (block,) = toml_blocks(section("configuration.md", "## Settings reference"))
    cfg = load_pair(tmp_path, block, "")
    assert cfg.actions["review"].persona == "reviewer"


def test_feedback_policy_examples(tmp_path: Path) -> None:
    defaults, policy = toml_blocks(section("feedback.md", "## Queue policies"))
    assert load_pair(tmp_path / "defaults", "", defaults).feedback == c.Feedback()
    cfg = load_pair(tmp_path / "policy", "", policy)
    assert cfg.feedback.on_success in cfg.actions


def test_documented_profile_and_gateway_settings(tmp_path: Path) -> None:
    blocks = toml_blocks(section("configuration.md", "## Agent profiles"))
    cfg = load_pair(tmp_path, "", "\n".join(blocks))
    assert cfg.profiles["Deep review"].extra_args == ["--memory=16g"]
    assert cfg.profiles["Pi via gateway"].gateway and cfg.network.agent_proxy


def test_bundled_skill_config_examples(tmp_path: Path) -> None:
    skill = DOCS.parent / "src/project_sandbox_tui/skills/sbx-tui-config/SKILL.md"
    blocks = toml_blocks(skill.read_text())
    cfg = load_pair(tmp_path, "", "\n".join(blocks))
    assert cfg.workflows["spec"].steps[-2:] == ["human-review", "host:test"]
    assert cfg.profiles["browser-tests"].extra_args


def test_workflow_example_with_project_actions(tmp_path: Path) -> None:
    (block,) = toml_blocks(section("feedback.md", "## Project workflows"))
    path = c.workflow_dir(tmp_path) / "spec.toml"
    path.parent.mkdir(parents=True)
    path.write_text(block)
    c.WorkflowTrust.scan(tmp_path)[0][0].trust()
    cfg = c.load(tmp_path)
    workflow = cfg.workflows["spec"]
    steps = [workflow.planning_action, *workflow.steps]
    assert steps == ["spec/plan", "spec/check", "spec/implement", "spec/chores"]
    assert [cfg.actions[s].persona for s in steps] == [
        "planner",
        "checker",
        "implementer",
        "chore-runner",
    ]
    assert workflow.pass_state_keys == ["spec_path"] and not workflow.result_state_keys


def test_project_workflow_matches_documented_example(tmp_path: Path) -> None:
    root = DOCS.parent
    project = root / c.PROJECT_CONFIG_NAME
    spec = c.workflow_dir(root) / "spec.toml"
    if (root / "PKG-INFO").is_file() and not (project.exists() and spec.exists()):
        pytest.skip("checkout-local configuration is excluded from the source distribution")
    # This repository's project config and workflow file load together.
    repo = tmp_path / "repo"
    (repo / c.PROJECT_CONFIG_NAME).parent.mkdir(parents=True)
    (repo / c.PROJECT_CONFIG_NAME).write_text(project.read_text())
    c.ProjectTrust.check(repo).trust()
    copy = c.workflow_dir(repo) / "spec.toml"
    copy.parent.mkdir(parents=True)
    copy.write_text(spec.read_text())
    c.WorkflowTrust.scan(repo)[0][0].trust()
    cfg = c.load(repo)
    assert not cfg.workflow_problems and set(cfg.workflows) == {"pre-release", "spec"}
    assert cfg.workflows["pre-release"].steps == ["check", "human-review", "host:smoke"]
    (block,) = toml_blocks(section("feedback.md", "## Project workflows"))
    example_repo = tmp_path / "example"
    example = c.workflow_dir(example_repo) / "spec.toml"
    example.parent.mkdir(parents=True)
    example.write_text(block)
    c.WorkflowTrust.scan(example_repo)[0][0].trust()
    documented = c.load(example_repo)
    assert cfg.workflows["spec"] == documented.workflows["spec"]
    for name, action in documented.actions.items():
        assert cfg.actions[name].persona == action.persona


def test_shareable_workflow_example(tmp_path: Path) -> None:
    (block,) = toml_blocks(section("configuration.md", "## Shareable workflow files"))
    path = c.workflow_dir(tmp_path) / "spec.toml"
    path.parent.mkdir(parents=True)
    path.write_text(block)
    c.WorkflowTrust.scan(tmp_path)[0][0].trust()
    cfg = c.load(tmp_path)
    assert cfg.workflows["spec"].steps == ["human-review", "host:spec/test"]
    assert "scripts/test.sh" in cfg.commands["spec/test"]


def test_workflows_progression_example(tmp_path: Path) -> None:
    (block,) = toml_blocks(
        section("workflows.md", "## Stage 3: Multi-step project workflows (`:workflow`)")
    )
    path = c.workflow_dir(tmp_path) / "spec.toml"
    path.parent.mkdir(parents=True)
    path.write_text(block)
    c.WorkflowTrust.scan(tmp_path)[0][0].trust()
    cfg = c.load(tmp_path)
    assert not cfg.workflow_problems
    workflow = cfg.workflows["spec"]
    assert workflow.planning_action == "spec/plan"
    assert workflow.first_step_interactive is True
    assert workflow.steps == ["spec/check", "spec/implement", "human-review", "host:spec/test"]
    assert workflow.pass_state_keys == ["spec_path"]
    assert cfg.commands["spec/test"] == "uv run pytest -q"
