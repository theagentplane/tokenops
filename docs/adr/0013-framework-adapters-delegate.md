# 0013. Govern agent frameworks by wrapping their own model object, not by converting requests

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-14 |
| Deciders | Tisha Chawla, Susheem Koul |

## Context

`wrap_complete` governs one call shape: `complete(provider, model, messages) -> ModelResponse`,
text in and text out. The LangChain adapter converts to and from that shape. CrewAI, AutoGen and
the OpenAI Agents SDK call their model through an object they own and pass tools, handoffs and
structured output that this shape cannot carry; converting would drop them. The Claude Agent SDK
makes its model calls inside the Claude Code process, out of reach of a pre-call check.
Issue [#61](https://github.com/theagentplane/tokenops/issues/61) asks for adapters beyond
LangChain without forking `wrap_complete`.

## Options considered

### Option A: delegate (chosen)

Each adapter wraps the framework's own model object. `GovernedCalls` (in `tokenops.adapters.delegate`)
passes `wrap_complete` a dispatch that runs the framework's real call and returns only its token
counts. Async frameworks run the governed call in a worker thread and the framework's call on the
caller's event loop.

- Good: tools, handoffs and structured output pass through untouched; one governance path
  (`wrap_complete`), no fork; halting and spend accounting work the same as everywhere else.
- Bad: steering that rewrites the request (model swap, output cap, injected guidance,
  compaction) is not applied, because the request is never in TokenOps' shape. Streaming is
  refused, not governed.

### Option B: convert each framework's request to `complete` and back

- Good: steering would apply.
- Bad: one converter per framework per feature (tools, handoffs, schemas); anything not converted
  is lost silently.

## Decision

Option A. New public API: `GovernedModel` (OpenAI Agents SDK), `GovernedChatCompletionClient`
(AutoGen), `GovernedLLM` (CrewAI), each under `tokenops.adapters`, and `RunBudget` for the Claude
Agent SDK, which records each assistant turn's tokens as it arrives, raises `Halt` once the run is
out, and denies further tool calls through a `PreToolUse` hook. New extras: `openai-agents`,
`autogen`, `crewai`, `claude-agent-sdk`.

## Consequences

- With these adapters a run halts; it does not steer. Documented in
  [the guide](../guides/framework-adapters.md).
- The Claude Agent SDK can overshoot the budget by one model turn, because the check runs after
  the turn, not before it.
- As with `wrap_complete`, the call that crosses the cap is made and recorded; the next one halts.
- The adapters follow each framework's model interface, so a breaking change there needs a release
  here; tests skip when a framework is not installed.
