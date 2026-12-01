# 0012. Publish the Claude Code plugin's CLI to PyPI as `tokenops`, so `uvx tokenops doctor` runs without the plugin

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-01 |
| Deciders | Tisha Chawla, Susheem Koul |

## Context

`/tokenops:doctor` (ADR 0009, ADR 0011) needs the plugin: add the marketplace, install the plugin, restart.
Someone who reads about it in an issue thread or a post has to do all three before seeing a
result. The CLI behind the plugin (`integrations/claude-code/scripts`) is standard library only,
so it can be packaged as is. `uvx` (and `pipx run`) can run a PyPI package in one command without
installing it. The names `tokenops`, `tokenops-cc`, `tokenops-claude`, `tokenops-why` and
`claude-why` were all free on PyPI on 2026-12-01.

## Options considered

### Option A: a PyPI package named `tokenops`, built from the plugin folder

A `pyproject.toml` in `integrations/claude-code` packages `tokenops_cc` and `tokenops_cli` with a
`tokenops` console script. The command is `uvx tokenops doctor` (`uvx tokenops` runs the same).

- Good: one short command; the same code as the plugin, no copy; no dependencies.
- Bad: the library is `agent-tokenops` and this package is `tokenops`, so the two names can be
  confused; the package has to be released alongside the plugin.

### Option B: a longer name (`tokenops-cc`)

- Good: no confusion with the library.
- Bad: `uvx tokenops-cc doctor` is longer and reads less clearly in a post.

### Option C: run from git (`uvx --from git+https://github.com/...#subdirectory=... tokenops doctor`)

- Good: nothing to publish.
- Bad: too long to share, and it builds from whatever is on the branch.

### Option D: an npm package for `npx`

- Bad: the CLI is Python; an npm wrapper would still need Python, or a second implementation.

## Decision

We will publish the plugin's CLI to PyPI as `tokenops` (Option A), version-matched to the plugin.
The short command is what makes it shareable; we advertise `uvx tokenops doctor` because it says what it does and matches `/tokenops:doctor`. We do not use "claude" in the package name: it is Anthropic's product name, and a package named after it reads as an official tool. The README says which package is which.

## Consequences

- **Good:** `uvx tokenops doctor` works on any machine with uv and Claude Code transcripts; outside
  the plugin it tells the user how to install the plugin for the warning.
- **Bad or risky:** a second package to release; anyone who `pip install tokenops` expecting the
  governance library gets the Claude Code CLI instead.
- **Follow-ups:** a release step (build and upload from `integrations/claude-code`); claim the
  name before announcing the command.

## Impact on other repositories

None.

## Links

ADR 0009 (plugin), ADR 0011 (the doctor names prompts).
