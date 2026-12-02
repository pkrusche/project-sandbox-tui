# Design

## Context

- The launcher (0.5.0) adds provider hosts in firewall mode from the agent
  (`claude` → Anthropic, `codex` → OpenAI, `copilot` → GitHub) and from
  `--allow-anthropic`, `--allow-openai` and `--allow-github`.
- The launcher rejects `--allow-anthropic`, `--allow-openai` and
  `--allow-destination` with `--egress sidecar` (the shared sidecar policy
  always admits Anthropic and OpenAI) and with `--internet-proxy` (the proxy
  owns destination policy). With `--agent-proxy` the gateway address is
  admitted and nothing else.
- `security.level_flags(cfg, level, agent)` returns the network and VCS flags
  of a level. Without a level, `sandbox.build_argv` emits the `[network]`
  flags. `commit_summary.py` pins its runs to the level 3 flags.
- A launch setup comes from a persona and provider row, a named profile, or
  custom form fields (`ResolvedSetup` → `LaunchSpec`). Actions in the main
  config may set their own `agent`; actions in workflow files are persona-only.
- The catalogue rows are Codex, Claude Code, three gateway rows and three
  Copilot rows. No row runs Pi or OpenCode on host credentials.

## Goals / Non-Goals

**Goals:**
- A level never opens a provider host that the launch setup did not ask for.
- A direct Pi or OpenCode profile works again after one explicit edit, and
  doctor tells the user which edit.
- The launcher never receives a provider flag in a mode where it rejects it.

**Non-Goals:**
- A provider setting for Google or other vendors: the launcher has no flag.
- Editing the sidecar's `egress.toml` from sbx-tui.
- Changing how `network.allow_github` works.

## Decisions

### D1 Explicit `providers` for profiles, defaults and own-agent actions
`providers` is a list with the values `anthropic` and `openai`. The key is
valid wherever `agent` is valid. A missing key and an empty list both emit no
flag; they differ only for doctor (D5). The setting is accepted for every
agent, and for Claude and Codex an entry that repeats the agent's own provider
is redundant but allowed.
*Alternative:* derive from the model name. Rejected by the project owner for
profiles: a profile's model string is free text and a wrong guess silently
opens or closes a provider.

### D2 Persona selections derive from the provider row
`catalogue.row_providers(cfg, row)` returns `()` for gateway rows and for rows
whose agent is `claude`, `codex` or `copilot`, and otherwise the row's vendor
when it is `anthropic` or `openai`. With the current rows the result is always
empty. The rule is specified now so that a future direct Pi or OpenCode row
needs no further decision.

### D3 One function decides whether provider flags apply
`security.provider_flags(cfg, spec, level)` returns the flags when all hold:
the launch does not use the gateway; `network.internet_proxy` is empty; and the
egress is the launcher firewall (level 2, levels 3 to 5 with
`security.egress = "firewall"`, or no level with `network.no_firewall` false);
and the discovered launcher has the flags (D6). `level_flags`, the no-level
branch of `build_argv` and `commit_summary` all call it, so the three paths
cannot drift.
Provider flags are emitted at levels 3 to 5 because those levels mean "agent
API only", and for a direct Pi or OpenCode launch the provider is the agent
API.

### D4 Custom launches: a form field, not CLI arguments
The custom form shows a providers field (none / anthropic / openai / both)
when the agent is Pi, OpenCode or Bash and the gateway is off. It is remembered
with the other custom settings. The flags stay managed in custom CLI arguments
so that a level remains the only source of network flags.
*Alternative:* allow the two flags in custom CLI arguments only. Rejected: it
needs an exception in `managed_conflicts` and hides the widening from the
level preview.

### D5 Doctor warns only where the key is missing
For each of `defaults`, every profile and every own-agent action: when the
agent is `pi` or `opencode`, the selection does not use the gateway, has no
`providers` key and no `--pi-ollama`, and `network.internet_proxy` is empty,
doctor warns with the key to add, for example
`profiles.local.providers = ["anthropic"]`, or `[]` to keep the session
without a provider. Bash selections are not warned about: a shell without a
provider is the normal case.
A warning rather than a failure: the launch still starts, and the launcher
prints its own notice.

### D6 Discovery
`Capabilities` gains `provider_flags` and `destination_flag` (from `--help`,
with `has_option`). When discovery succeeded and a flag is missing, sbx-tui
omits it and says so in the preview. A fallback snapshot assumes the flags
exist, because the minimum supported launcher has them. `CACHE_VERSION`
becomes 3.

### D7 `network.allow_destinations`
A list of `HOST:PORT` strings (port 1 to 65535, IPv6 literals in brackets),
validated at config load for shape only; the launcher checks that addresses
are public. It is emitted where `network.extra_domains` is: level 2 and
projects without a level, and never behind an Internet proxy. Like
`extra_domains` it may be set in the project config.

## Risks / Trade-offs

- A provider flag admits the provider's hosts to everything in the session,
  not only to the agent → previews show the flag, and doctor lists which
  selections open which provider.
- Existing direct Pi and OpenCode profiles stop reaching their provider until
  edited → doctor warning, changelog entry, launcher notice at launch.
- A queued job saved before this change has no providers → it runs with the
  providers of its profile or row as resolved when it was queued, which is
  none; the user re-queues it after editing the profile. Documented.

## Open Questions

- Should the custom-launch providers field (D4) ship in this change, or should
  custom Pi and OpenCode launches require a profile at first?
