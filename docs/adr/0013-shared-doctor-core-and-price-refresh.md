# 0013. One doctor core for every coding-agent plugin, copied into each; price refresh is opt-in

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-17 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

The Claude Code plugin (ADR 0009, 0010, 0011) reads Claude Code transcripts, prices them, finds
the causes and runs the saver hooks. TokenOps is adding the same doctor and saver mode for Codex
CLI, Gemini CLI and Antigravity CLI. Most of the plugin does not depend on Claude Code: prices,
cost by cause, the report, the resume guard's arithmetic, smart RTK's rules and the A/B test.
Each agent installs only its plugin's own folder, so a plugin cannot import code from elsewhere in
this repository.

Providers cache differently. Anthropic bills writing the cache (1.25x or 2x input); Gemini's
implicit cache has no write price; OpenAI reports cache writes but Codex logs show none. After a
cache expires, Claude pays a cache write and the others pay uncached input at the full price.

Prices ship inside the plugins and go stale. Susheem decided (2026-12-16) that refreshing prices
is opt-in, that the plugin nudges the user when prices are 7, 15, 30, 45 days old and every 15
days after, and that a command forces a refresh.

## Options considered

### Option A: a shared core, copied into each plugin by a sync script

`integrations/core/tokenops_core/` is the source. `scripts/sync-agent-plugins.py` writes its
price file from `tokenops.framework.pricing` and copies it into `integrations/<agent>/scripts/`.
A test fails while a copy is stale. Each plugin keeps only its log reader, its hook I/O, its
manifest and a `Surface` profile (names, commands, cache lifetime, whether the cache has a write
price).

- Good: one engine, so a fix or a price lands in every agent; adapters stay small.
- Bad: generated copies in the repository; a contributor must run the sync script.

### Option B: one plugin per agent with its own code

- Good: no shared code to keep compatible.
- Bad: four copies of the pricing and cause logic drift apart.

### Option C: a pip-installed core

- Good: no copies.
- Bad: every user must install a Python package before the plugin works (rejected in ADR 0009).

## Decision

We will take Option A. The usage shape in the core is Anthropic's (uncached input, cache reads,
5-minute and 1-hour cache writes, output); readers map their agent's log into it. Where the
cache has no write price, a break is detected from uncached input instead of cache writes.

Prices: the plugin makes no network request unless the user asks. `tokenops prices refresh`
(`/tokenops:prices refresh` in the plugin) fetches LiteLLM's public price list once and saves it
in the plugin's data folder, over the shipped prices. `tokenops prices auto on` lets the doctor
refresh when the copy is a day old. Otherwise the doctor prints one nudge when prices reach 7,
15, 30, 45 days old and so on, once per step.

## Consequences

- **Good:** a new agent needs a reader, hooks and a manifest. Prices carry their date
  (`PRICES_AS_OF`).
- **Bad or risky:** a refreshed price list is a second price source on that user's machine, by
  their choice; LiteLLM's names must keep matching the agents' model ids. The Claude Code plugin's
  README no longer says it never makes a network request.
- **Follow-ups:** the Codex, Gemini CLI and Antigravity plugins.

## Impact on other repositories

None.

## Links

ADR 0009, 0010, 0012. Plan: "Multi-agent doctor: architecture and launch plan" (Claude Doc).
