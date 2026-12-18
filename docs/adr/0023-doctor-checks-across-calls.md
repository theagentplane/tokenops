# 0023. The doctor checks patterns across calls, in the shared core

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

On 17 December we ran the Claude Code doctor on one of our own sessions that cost about $40. It found
the cost but missed the causes, because it only explains one prompt at a time and splits cost by token
type:

- There was no per-session view, and turns started by another program (a wake or relay in a
  Claude project thread) had no typed text, so all of them showed as one "(no typed prompt)".
- About 91k tokens of system prompt and tool definitions were re-read on every call, about 38% of the
  cost. The report folded that into "Re-reading context".
- 374 Bash calls each added little but re-read about 240k tokens of context.
- The session already auto-compacted, but context only fell to about 140k; the report still said
  `/compact`.
- 1-hour cache writes (2x the input price, against 1.25x for 5 minutes) were 17% of the cost, with
  few pauses for the longer cache to bridge. The report suggested the 1-hour cache to anyone on 5
  minutes, whatever their gaps.

## Decision

We add `tokenops_core.checks`, which works only from the calls every surface's reader already
produces, so all eight agents get the same checks (ADR 0013):

- **Sessions:** a table of the costliest sessions, and `doctor --session last|ID` for a report of one.
- **Fixed overhead:** a session's smallest context is an upper bound for what every call carries; that
  share of each call's input cost is reported when it is 15% or more.
- **Round trips:** calls that added under 2k new tokens and wrote under 1k but re-read 50k or more.
- **Compaction:** a context that falls to 60% or less of the call before; when 100k or more is
  kept, the advice is `/clear` with a note, also on the prompt's own line.
- **Cache lifetime:** the 1-hour premium against what it saved on gaps of 5 to 60 minutes, and the
  other way round for 5-minute caches. The advice follows whichever is cheaper.

Two inputs are optional and surface-specific: calls per tool name and files read again unchanged in
the same session (the Claude Code reader counts both; others can add them later). The Claude Code
reader also names turns another program started, such as `(automated: wake)`.

## Consequences

- The checks are lenses, not a partition: fixed overhead and round trips overlap "Re-reading
  context", so their percentages are not meant to add up.
- The overhead figure is an upper bound: the first call of a session also carries the first message.
- `--session` leaves out tool output, which is counted over all sessions.
