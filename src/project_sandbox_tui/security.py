"""Security levels: an isolation scale compiled to launcher flags.

1. ``--no-firewall``
2. ``--egress=firewall`` with ``--extra-domain`` for the project's package sources
   and ``network.extra_domains`` (plus ``--allow-github`` when configured)
3. level 2 without automatically added package sources
4. the egress backend only (``security.egress``: sidecar or firewall), i.e. agent API
5. level 4 plus ``--vcs-access=read-only``
6. level 4 plus ``--vcs-access=hidden``

When a level is in effect it is the only source of network and VCS flags:
the same flags in ``extra_args`` are refused rather than appended, because the
launcher accumulates repeatable flags and has no negation for ``--no-firewall``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from project_sandbox_tui.capabilities import Capabilities, flag_value
from project_sandbox_tui.config import LEVELS, Config

if TYPE_CHECKING:
    from project_sandbox_tui.sandbox import LaunchSpec

LEVEL_LABELS: dict[int, str] = {
    1: "1 · no firewall",
    2: "2 · firewall + package sources",
    3: "3 · firewall without package sources",
    4: "4 · agent API only",
    5: "5 · API only, VCS read-only",
    6: "6 · API only, no VCS",
}

BUILD_SOURCES: dict[str, tuple[str, ...]] = {
    "python-uv": ("pypi.org", "files.pythonhosted.org"),
    "rust-cargo": ("crates.io", "index.crates.io", "static.crates.io"),
    "node-npm": ("registry.npmjs.org",),
}

# Flags levels own; with a level in effect they may not come from extra_args.
MANAGED_FLAGS: tuple[str, ...] = (
    "--no-firewall",
    "--egress",
    "--extra-domain",
    "--allow-github",
    "--allow-anthropic",
    "--allow-openai",
    "--allow-destination",
    "--vcs-access",
    "--pi-ollama",
    "--internet-proxy",
    "--no-internet-proxy-preflight",
    "--ca-cert",
    "--build-proxy",
    "--build-no-proxy",
    "--build-ca-cert",
)
_HINTS: dict[str, str] = {
    "--no-firewall": "use level 1 for the jobs that need it",
    "--extra-domain": "use network.extra_domains with level 2 or 3",
    "--allow-github": "use network.allow_github with level 2 or 3",
    "--allow-anthropic": "use the profile's providers setting",
    "--allow-openai": "use the profile's providers setting",
    "--allow-destination": "use network.allow_destinations with level 2 or 3",
    "--vcs-access": "use level 5 (read-only) or 6 (hidden)",
    "--egress": "set security.egress in the global config",
    "--pi-ollama": "remove it; no security level reaches a host-run Ollama",
}
_CORPORATE_HINT = "set the network setting in the global config"


def below_default(level: int, default: int) -> bool:
    """Compare levels by isolation."""
    return LEVELS.index(level) < LEVELS.index(default)


def effective_level(cfg: Config, spec: LaunchSpec) -> int | None:
    """The job's level, else the project default; None keeps the earlier behaviour."""
    return spec.level or cfg.security.level or None


def _firewall_access(
    cfg: Config, level: int | None, gateway: bool, extra_args: Sequence[str]
) -> tuple[bool, bool]:
    """Whether the effective launch accepts provider and destination allowances."""
    args = [*cfg.sandbox.extra_args, *extra_args]
    if cfg.network.internet_proxy or flag_value(args, "--internet-proxy"):
        return False, False
    if level is None:
        firewall = (
            not cfg.network.no_firewall
            and "--no-firewall" not in args
            and flag_value(args, "--egress") in (None, "firewall")
        )
    else:
        firewall = level in (2, 3) or (level in (4, 5, 6) and cfg.security.egress == "firewall")
    direct = not (gateway or flag_value(args, "--agent-proxy"))
    return firewall and direct, firewall and level in (None, 2, 3)


def provider_flags(
    cfg: Config,
    level: int | None,
    providers: Sequence[str],
    gateway: bool,
    caps: Capabilities,
    extra_args: Sequence[str] = (),
) -> list[str]:
    allow_providers, _ = _firewall_access(cfg, level, gateway, extra_args)
    if not allow_providers:
        return []
    return [f"--allow-{p}" for p in dict.fromkeys(providers) if p in caps.provider_flags]


def destination_flags(
    cfg: Config, level: int | None, caps: Capabilities, extra_args: Sequence[str] = ()
) -> list[str]:
    _, allow_destinations = _firewall_access(cfg, level, False, extra_args)
    if not allow_destinations or not caps.destination_flag:
        return []
    return [f"--allow-destination={d}" for d in cfg.network.allow_destinations]


def level_flags(
    cfg: Config,
    level: int,
    agent: str = "",
    *,
    providers: Sequence[str] = (),
    gateway: bool = False,
    caps: Capabilities | None = None,
    extra_args: Sequence[str] = (),
) -> list[str]:
    """Exactly the network and VCS flags ``level`` compiles to."""
    if level == 1:
        return ["--no-firewall"]
    caps = caps or Capabilities()
    provider_args = provider_flags(cfg, level, providers, gateway, caps, extra_args)
    if level in (2, 3):
        flags = ["--egress=firewall"]
        n = cfg.network
        if not n.internet_proxy:  # the proxy controls which hosts are reachable
            domains = [
                *(BUILD_SOURCES.get(cfg.project.build, ()) if level == 2 else ()),
                *n.extra_domains,
            ]
            flags += [f"--extra-domain={domain}" for domain in dict.fromkeys(domains)]
            if n.allow_github:
                flags.append("--allow-github")
        return [*flags, *destination_flags(cfg, level, caps, extra_args), *provider_args]
    flags = [f"--egress={cfg.security.egress}"]
    if level == 5:
        flags.append("--vcs-access=read-only")
    elif level == 6:
        flags.append("--vcs-access=hidden")
    return [*flags, *provider_args]


def level_hint(
    cfg: Config,
    level: int | None,
    agent: str = "",
    *,
    providers: Sequence[str] = (),
    gateway: bool = False,
    caps: Capabilities | None = None,
    compact: bool = False,
    extra_args: Sequence[str] = (),
) -> str:
    """One line for previews: the level, its backend, flags and caveats."""
    caps = caps or Capabilities()
    if level is None:
        parts = ["no security level: network flags from [network] and extra arguments"]
        if flags := destination_flags(cfg, level, caps, extra_args) + provider_flags(
            cfg, level, providers, gateway, caps, extra_args
        ):
            parts.append(" ".join(flags))
    else:
        parts = [f"level {level}" if compact else f"level {LEVEL_LABELS.get(level, str(level))}"]
        if level in (4, 5, 6) and not compact:
            parts.append(f"egress {cfg.security.egress}")
        parts.append(
            " ".join(
                level_flags(
                    cfg,
                    level,
                    agent,
                    providers=providers,
                    gateway=gateway,
                    caps=caps,
                    extra_args=extra_args,
                )
            )
        )
    if level in (2, 3) and cfg.network.internet_proxy:
        parts.append("the internet proxy's policy decides which hosts are reachable")
    if agent == "copilot" and level is not None and level >= 2:
        parts.append("Copilot also allows GitHub hosts (--allow-github is implied)")
    allow_providers, allow_destinations = _firewall_access(cfg, level, gateway, extra_args)
    if allow_providers:
        if set(providers).difference(caps.provider_flags):
            parts.append("launcher does not support the requested provider flags")
        if agent in ("pi", "opencode") and not set(providers).intersection(caps.provider_flags):
            parts.append("no model provider is reachable (see providers)")
    if allow_destinations and cfg.network.allow_destinations and not caps.destination_flag:
        parts.append("launcher does not support --allow-destination")
    return " · ".join(parts)


def _option(arg: str) -> str:
    return arg.partition("=")[0]


def managed_conflicts(args: Sequence[str]) -> list[str]:
    """Managed flags in ``args``, in ``--flag=value`` or ``--flag value`` form.

    argparse also accepts unambiguous abbreviations, so a prefix of a managed
    flag counts as that flag.
    """
    found: list[str] = []
    for arg in args:
        option = _option(arg)
        if not option.startswith("--") or len(option) <= 2:
            continue
        found += [flag for flag in MANAGED_FLAGS if flag.startswith(option)]
    return list(dict.fromkeys(found))


def conflict_message(key: str, flags: Sequence[str]) -> str:
    hints = list(dict.fromkeys(_HINTS.get(flag, _CORPORATE_HINT) for flag in flags))
    return f"{key} contains {', '.join(flags)}, which security levels control; " + "; ".join(hints)


def security_problems(cfg: Config, spec: LaunchSpec) -> list[str]:
    """Managed flags in the shared, profile or custom extra arguments of a launch
    that runs at a security level."""
    if effective_level(cfg, spec) is None:
        return []
    problems = []
    if flags := managed_conflicts(cfg.sandbox.extra_args):
        problems.append(conflict_message("sandbox.extra_args", flags))
    if flags := managed_conflicts(spec.extra_args):
        key = f"profiles.{spec.profile}.extra_args" if spec.profile else "custom CLI args"
        problems.append(conflict_message(key, flags))
    return problems
