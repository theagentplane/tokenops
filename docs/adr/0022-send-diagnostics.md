# 0022. Diagnostics the user reviews and sends, never telemetry

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

`saver-eval` (ADR 0021) tells a user that a saver cost them more, but not us, and not why. We need that to
fix a saver. Until now the plugins sent nothing, and users trust them with logs that hold their prompts
and code. Logs must never leave the machine, even from a user who agreed to share something.

## Options considered

### Option A: a command that sums up a window, shows everything, and sends only when told

- Good: the user sees the exact text before it goes; nothing to opt out of.
- Bad: few people will do it, so it is a sample of the willing, not a measurement of everyone.

### Option B: opt-in telemetry in the background

- Good: more data, more evenly spread.
- Bad: users cannot see each thing that is sent, which costs trust that a tool reading their logs needs.

### Option C: ask users to attach logs to an issue

- Good: full detail.
- Bad: prompts, code and paths in public.

## Decision

We will take Option A, as `send-diagnostics` in all eight plugins.

- **A closed schema.** Every value is a range or a word from a fixed list, and the payload is checked
  against it when it is built and again before it is sent. Anything else is refused, so leaving
  something private out does not depend on remembering to strip it. `TELEMETRY.md` lists every field.
- **Why it cost more** comes from two places. For a saver set to `ab`, the difference in cost per prompt is
  split by kind of token and by cause. Without an A/B, hooks note side effects as they happen: a file read
  again after a trim, a command run again after RTK rewrote it, a held message sent again.
- **`send` needs a `review`,** and sends that text unchanged. `DO_NOT_TRACK` refuses it.
- **The receiver is a Google Form** that asks for no email or sign-in, posted to with the standard library.
  Its address and field ids are one constant; an environment variable can replace it, with another
  Google Form only.

## Consequences

- **Good:** we can learn why a saver costs more without anyone's logs.
- **Bad or risky:** ranges hide small effects, and volunteers are not typical users. The form's address is
  public, so anyone can post junk to it; a submission proves nothing by itself. Google documents no
  API for submitting a form, so it may change; `send` then fails and says so. Google sees the sender's
  IP address, as `TELEMETRY.md` says. The side effects are hints: an agent may read a file again for
  its own reasons.
- **Follow-ups:** move to our own endpoint if the form is abused or outgrown.

## Impact on other repositories

None.

## Links

ADR 0017, ADR 0021; [`TELEMETRY.md`](../../TELEMETRY.md); `tests/agent_core/test_diagnostics.py`.
