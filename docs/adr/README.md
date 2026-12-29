# Architecture Decision Records

An ADR is a short note that records **one decision**: what we chose, why, what else we
considered, and what it costs us. We keep them in the repository so the reasoning stays next to
the code and survives people changing teams.

## When to write one

Write an ADR when a decision:

- changes how the system is structured (modules, layers, who owns what),
- changes a public interface, a data format or a schema,
- adds, removes or replaces a significant dependency or tool,
- adds or changes a policy, a policy parameter or a configuration key (a feature addition),
- is hard or expensive to reverse, or
- affects another repository (chronicle, primitives, control-plane, tokenops).

Do not write one for routine changes: a bug fix, a rename, a small refactor.

## How to write one

1. Pick the next number: look at the files in this folder and add one to the highest.
2. Copy [template.md](template.md) to `NNNN-short-kebab-title.md`.
3. Fill it in. Keep it to about one page.
4. Open a pull request. Start with status **Proposed**; set **Accepted** when the people
   named as deciders agree.
5. Add a row to the index below.

## Rules

- **An accepted ADR is not rewritten.** Fixing a typo is fine. To change a decision, write a new
  ADR that says it supersedes the old one, and update only the old ADR's status line and link.
- **One decision per ADR.**
- **Say what we gave up.** Every real decision has a cost; if the Consequences section lists
  only good things, it is not finished.
- **Decisions that span repositories** are recorded in the repository that owns the decision. The
  "Impact on other repositories" section says what must change elsewhere, and the other
  repositories link to the ADR.

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-ledger-writes-are-attempted-once.md) | Attempt each ledger write once; never retry an unknown outcome | Proposed |
| [0003](0003-ledger-spend-writes-are-asynchronous.md) | Send spend and completion writes in the background; keep admit and halt synchronous | Proposed |
| [0004](0004-policy-state-lives-in-process-except-shared-spend.md) | Keep policy state in process; only spend, in-flight and halt are shared | Proposed |
| [0005](0005-remove-trajectory-hint.md) | Remove the `trajectory_hint` template | Proposed |
| [0006](0006-layered-packages-with-deprecated-shims.md) | Layered packages, with the 1.0 paths kept as deprecated shims | Proposed |
| [0007](0007-progress-guard-input-repeat-detection.md) | Detect a stall from the unchanged input shown to the model, opt-in | Proposed |
| [0008](0008-budget-pace-policy.md) | Show the model its soft-budget usage and trend, in a new opt-in policy | Proposed |
| [0009](0009-claude-code-plugin.md) | Ship a Claude Code plugin from this repository, priced from the framework price book | Proposed |
| [0010](0010-claude-code-saver-mode.md) | Claude Code saver mode: opt-in, acts through hooks, keeps a saver only if it measures a saving | Proposed |
| [0011](0011-claude-code-doctor-names-prompts.md) | `/tokenops:doctor` names the prompts that ate the limit, in one report | Proposed |
| [0012](0012-claude-code-cli-on-pypi.md) | Publish the Claude Code plugin's CLI to PyPI as `tokenops`, so `uvx tokenops doctor` runs without the plugin | Proposed |
| [0013](0013-shared-doctor-core-and-price-refresh.md) | One doctor core for every coding-agent plugin, copied into each; price refresh is opt-in | Proposed |
| [0014](0014-codex-plugin.md) | Ship TokenOps for Codex as skills and hooks, installed from this repository's marketplace | Proposed |
| [0015](0015-gemini-cli-extension.md) | TokenOps for Gemini CLI: an extension whose commands are answered by a hook | Proposed |
| [0016](0016-antigravity-plugin.md) | TokenOps for Antigravity CLI: a plugin whose commands are answered by a hook | Proposed |
| [0017](0017-agent-governor-runs-the-sdk-policies.md) | The coding-agent plugins run the SDK's policies through one governor, best effort per agent | Proposed |
| [0018](0018-opencode-and-copilot-cli.md) | TokenOps for opencode (a JS plugin) and Copilot CLI (skills and hooks), on the governor | Proposed |
| [0019](0019-qwen-pi-output-trim-and-card.md) | TokenOps for Qwen Code and Pi; the output trim wherever hooks can replace output; a card to share | Proposed |
| [0020](0020-pi-saver.md) | Saver mode for Pi: its extension forwards events to the shared governor | Proposed |
| [0021](0021-per-saver-settings-and-evaluation.md) | Each saver is on, off or A/B tested, as the user sets; a command shows what each saved or cost | Proposed |
| [0022](0022-send-diagnostics.md) | Diagnostics the user reviews and sends, never telemetry | Proposed |
| [0023](0023-doctor-checks-across-calls.md) | The doctor checks patterns across calls (sessions, fixed overhead, round trips, compaction, cache lifetime) in the shared core | Proposed |
| [0024](0024-cursor.md) | TokenOps for Cursor: hooks record each turn's tokens in a local ledger the doctor reads | Proposed |
| [0025](0025-copilot-billed-ai-credits.md) | The Copilot doctor reports the AI credits each call was billed, from the session log | Proposed |
| [0026](0026-doctor-report-per-surface.md) | The doctor report puts the answer first and is written as ANSI text or Markdown, per surface | Proposed |
| [0027](0027-fixed-overhead-parts-and-unused-mcp.md) | The doctor names what every call starts with, and the MCP servers and skills never used | Proposed |
| [0028](0028-turn-off-unused-mcp-servers.md) | Saver mode switches off the MCP servers you never call or that never start, and leaves alone the ones you turn back on | Proposed |
| [0029](0029-claude-code-keep-warm.md) | Keep the Claude Code prompt cache warm with a background hook | Proposed |
| [0030](0030-list-unused-skills-by-name.md) | List the skills you never use by name only | Proposed |
| [0031](0031-spend-caps-stop-a-run.md) | Spend caps stop a run, and cover a segment over a time frame | Proposed |
| [0032](0032-cursor-user-hooks.md) | TokenOps for Cursor adds its hooks to the user's own hooks file | Proposed |

Decisions taken in the suite for the 1.0 rework (trace as run, governance pulled from the
database, halt as a trace attribute, no deduplication of ledger events, ledger counters) are
owned by the control-plane and Chronicle repositories; see
[issue 162](https://github.com/theagentplane/tokenops/issues/162) for the links. TokenOps ADRs
for its own decisions are added with the pull requests that make them.

Related repositories: [chronicle](https://github.com/theagentplane/chronicle), [primitives](https://github.com/theagentplane/primitives),
[control-plane](https://github.com/theagentplane/control-plane), [tokenops](https://github.com/theagentplane/tokenops).
