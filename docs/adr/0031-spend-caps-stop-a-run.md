# 0031. Spend caps stop a run, and cover a segment over a time frame

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-28 |
| Deciders | Susheem Koul |

Replaces the spend cap paragraph of [ADR 0017](0017-agent-governor-runs-the-sdk-policies.md). The rest
of 0017 stands.

## Context

The spend cap (ADR 0017) was checked only when the user sent a message, and sending the message again
went through. An unattended run is one message, so a run that started under the cap could spend any
amount: a Codex log at three times its cap was not stopped. There was one cap per agent, for a session
or a day. Users ask for a budget for a run, a project or a model, "from now".

Two tests came before this decision:

- **Is the log current inside a run?** The hook before a tool call can read the session's log, which was
  0 or 1 model calls behind in Claude Code 2.1.358 and 0 behind in Codex 0.180.0. Reading a 49 MB log took
  0.41 s.
- **Does a refused agent stop?** In 4 short runs with real models (Claude Code with Sonnet 5.5 and Opus
  5.5, Codex with GPT-6 Luna twice), each agent made no further call after it read the refusal and wrote a
  correct summary.

## Options considered

### Option A: refuse tool calls before they run

- Good: every agent but Cursor documents it. The tool that is running finishes, and the model has one
  more turn to say what is done and what is left.
- Bad: the check runs before every tool call. The model call that passes the cap has already been paid.

### Option B: end the turn from the hook (`continue: false` or the agent's own form)

- Good: no more model calls at all.
- Bad: the work stops with no summary, and Codex does not support it before a tool call.

## Decision

We will take Option A. In saver mode, once a cap is reached:

- every tool call is refused, with a message that asks for a short summary and names the command to go on;
- every message is held. Sending it again no longer goes through;
- `cap +<dollars>` allows that much more from that moment, then stops again. `cap off` removes the caps.
  A TokenOps command runs at the limit only when the user typed it, so the agent cannot lift its own cap.

A cap is an amount over a time frame (`session`, `day`, `week`, or the next `<N>h`), and may be narrowed
to a `project` or a `model` and start `now`. Several apply at once; the message names the one reached.

Sums are plain arithmetic in `tokenops_core/caps.py`, not the SDK's `cost_budget`: the SDK ledger has no
time windows (`period` is a label) and no project or model segment together with them, and its engine
needs Python 3.10 where the plugins support 3.9. The action log keeps the name `cost_budget`.

Caps that span sessions read what each session leaves in `spend/`, per minute and model. Setting a `day`
or `week` cap reads the agent's logs once, so spend before that moment counts.

## Consequences

- **Good:** a run stops at its budget without anyone watching. Copilot CLI gets a cap: its hooks cannot
  hold a message, but they can refuse a tool. Subagents with logs of their own (Codex, Gemini CLI, Qwen
  Code, opencode) count too.
- **Bad or risky:** the hook runs before every tool, not only the shell: about 0.1 s in Claude Code with
  a small log. Spend passes the cap by about one model call. Dollars are API list prices.
- **Not stopped:** Cursor inside a turn (its hooks report tokens when a turn ends) and Codex's hosted
  tools, such as web search. An answer that uses no tool is never cut off.
- **Accepted:** a project is its folder's name, so two folders with one name share a cap. A model cap
  lets the same message through once when sent again, because the log cannot show that the user switched
  models. Like every hook here, the cap fails open.
- **Follow-ups:** one cap across agents, a cap per tool, and a cap on a plan's percentage.

## Impact on other repositories

None.

## Links

ADR 0017, 0018, 0020, 0024. [openai/codex#71022](https://github.com/openai/codex/issues/71022).
