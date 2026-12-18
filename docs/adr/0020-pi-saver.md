# 0020. Give Pi the full saver mode, through its extension events

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

ADR 0019 shipped Pi with the doctor only and left a saver as a follow-up. Pi 1.0.2's extension events
can carry every decision the shared governor makes: `input` can hold a prompt, `tool_call` can change
a command, `tool_result` can replace what the model reads, and `ctx.abort()` ends a turn.

## Options considered

### Option A: forward the events to the shared governor in Python

- Good: the same policies, settings and wording as the other agents; the adapter stays thin.
- Bad: each event starts a Python process while saver mode is on.

### Option B: write the savers in JavaScript inside the extension

- Good: no process per event.
- Bad: a second copy of the policies and prices, which would drift.

## Decision

We will take Option A, as for opencode (ADR 0018).

- `index.js` reads the saver switch itself, so with saver mode off no event starts Python.
- Every event fails open.
- Only a new prompt can be held: a message that steers a running turn, or that another extension
  sends, passes.
- Calls made by another tool (a codemode script) are left alone, because the script reads the output.

This replaces "Pi gets the doctor only" in ADR 0019, and Pi joins the agents with a spend cap.

## Consequences

- **Good:** seven of the eight agents can hold a prompt; only Copilot CLI cannot.
- **Bad or risky:** saver mode adds a Python start to each prompt and tool call. Trimming a result
  drops its structured content, which Pi would otherwise keep beside the text.
- **Follow-ups:** an install that needs no clone.

## Impact on other repositories

None.

## Links

ADR 0017, ADR 0018, ADR 0019; `tests/agent_live`, which runs the saver in the real Pi.
