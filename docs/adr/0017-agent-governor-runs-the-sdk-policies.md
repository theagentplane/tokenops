# 0017. The coding-agent plugins run the SDK's policies through one governor, best effort per agent

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

The Claude Code, Codex, Gemini CLI and Antigravity plugins (ADR 0009, 0014, 0015, 0016) share a
doctor core (ADR 0013) and two savers: the resume guard and smart RTK (ADR 0010). The SDK's
framework (`src/tokenops/framework`) holds the policies TokenOps governs agents with
(`tool_output_cap`, `progress_guard`, `tool_output_prune`, `cost_budget` and others). The plugins
did not use them: they run without the `agent-tokenops` package or Chronicle installed.

The four agents' hooks can do different things:

| After / before | Claude Code | Codex | Gemini CLI | Antigravity |
|---|---|---|---|---|
| Hold a prompt | yes | yes | yes | yes |
| Rewrite a shell command | yes | yes | yes | yes |
| Add context after a tool | yes | no | yes | no |
| Replace a tool's output | MCP tools only | no | yes | no (no output in the payload) |
| Stop the turn after a tool | yes | no | yes | no |

The maintainer asked for one architecture that reuses the SDK's engine as much as possible, with
an adapter per agent that covers as many savings policies as that agent's hooks allow.

## Options considered

### Option A: one governor in the shared core, running a generated copy of the SDK framework

`scripts/sync-agent-plugins.py` copies `src/tokenops/framework` into each plugin as
`tokenops_engine` (leaving out `boundary.py`, which needs Chronicle, and replacing Chronicle's
`AbortCall` with a local class). `tokenops_core.governor.handle(event, can)` builds the SDK
`Governor` with the SDK's own `build_governance_stack`, replays the session's recent tool steps
into its in-memory ledger, and turns the actions into one `Decision`. Each agent's adapter maps
its payload to an `Event`, declares what its hooks can do (`can`), and renders the `Decision`.

- Good: one policy implementation for the SDK and the plugins; a policy fixed or added in the
  framework reaches every agent on the next sync. The engine is standard library only.
- Good: a decision an agent cannot carry is never made, so a weaker agent loses a saving, not
  correctness: the output cap trims where output can be replaced, adds a note where only context
  can be added, and stays quiet where neither is possible.
- Bad: about 50 generated files per plugin; the engine needs Python 3.10, so on 3.9 only the
  guard and RTK run.

### Option B: reimplement the policies the agents need inside the doctor core

- Good: smaller plugins; works on Python 3.9.
- Bad: two implementations of each policy that drift apart, against "one price source" and the
  repository's reuse of primitives.

## Decision

We will take Option A. Saver mode turns on, by default, the resume guard, smart RTK,
`tool_output_cap` (8,000 tokens) and `progress_guard`. `tool_output_prune` and any other tool
policy can be turned on with `saver policy <name> on`. A spend cap (`saver cap <dollars>
[day|session]`) runs the SDK's `cost_budget` policy over the session's model calls, priced from
the plugin's price table, and holds the next prompt once; sending it again goes through, and it
warns again after another quarter of the cap. Every step fails open.

## Consequences

- **Good:** Claude Code and Gemini CLI get the SDK's tool policies; all four agents get the
  spend cap; new SDK policies need only a capability check, not a port.
- **Bad or risky:** progress_guard's state is replayed from at most 30 saved tool steps per
  session, so its window is bounded; the copies are large in a diff (marked generated). Claude
  Code cannot replace a built-in tool's output, so there the cap is a note to the model.
- **Follow-ups:** a pre-call model hook (Gemini `BeforeModel`, agy `PreInvocation`) could run
  `pre_call` policies such as `context_compaction` and model routing; Codex may gain output hooks.

## Impact on other repositories

None.

## Links

ADR 0009, 0010, 0013, 0014, 0015, 0016.
