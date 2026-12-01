# 0011. `/tokenops:doctor` names the prompts that ate the limit, in one report

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-01 |
| Deciders | Tisha Chawla, Susheem Koul |

## Context

The most active Claude Code issues about limits (#16157, #38335; over 2,000 comments together)
describe single prompts that used a large part of a 5-hour window, with no way to see which
prompt or why. `/tokenops:doctor` (ADR 0009) split usage by cause over 30 days but did not point
at a prompt. On our own last 30 days, the single most expensive message in a typical 5-hour
window was 17% of that window, and in 86 of 104 windows it was the first message after a break of
an hour or more.

Several tools already report totals (ccusage, CodeBurn), and a mod warns before a costly message
after a break. None names the prompt, the cause and the cheaper alternative per prompt.

A first version added this as a second command, `/tokenops:why`. Run side by side, the two
commands gave different numbers for the same thing (breaks were 31% in one and 38% in the other),
because they used different periods, a different break rule and a different reader.

## Options considered

### Option A: a separate `/tokenops:why` command

- Good: the doctor stays as it was.
- Bad: two commands to learn, and two numbers for the same question unless both share all of
  their code; users who see both will ask which one is right.

### Option B: one doctor report

The doctor reads the transcripts once (`prompts.find`) and prints, in order: the break share and
its estimated saving when it is at least 10% of usage, the most expensive prompts, where usage
goes, and what to change.

- Good: one command, one number per question; the headline and the usage row are the same value.
- Bad: a longer report; the doctor's break rule and default period change (below).

### Option C: block expensive messages before they are sent

- Good: prevents the cost.
- Bad: interrupts work; saver mode's resume guard (ADR 0010) already does this, opt-in.

## Decision

We will make the prompts part of `/tokenops:doctor` (Option B) and not ship `/tokenops:why`.

- The unit is the prompt a person typed: every model call that follows it, subagent calls
  included, is counted under it, because one prompt can make hundreds of calls.
- Each of the top prompts (3 by default) shows its project, a cause (`CACHE EXPIRED`,
  `HUGE CONTEXT`, `LONG LOOP`, `BIG NEW INPUT` or `LONG REPLY`) from the largest share of its
  cost, its share of the 5-hour window, its multiple of the median prompt, and the estimated cost
  of `/compact` before the break or `/clear` with a short note.
- One break rule everywhere: a call more than the cache lifetime (1 hour or 5 minutes, from the
  call's own cache writes) after the previous one, writing at least 20,000 tokens and at least
  half of its context. Its cache writes are the "first message after a break" share.
- The default period is 7 days, the length of the weekly limit, instead of 30.
- `tokenops` with no subcommand runs the doctor.
- Prompts are clipped and key-like strings masked; `--redact` hides prompts and project names.

## Consequences

- **Good:** the first run gives a concrete answer from the user's own data; there is one number
  for each question; it points to the opt-in guard for prevention.
- **Bad or risky:** the doctor's numbers change for existing users (7 days by default, a stricter
  break rule that also catches 5-minute cache expiries). The 5-hour windows are approximated from
  the first prompt, not read from Anthropic's meter; counterfactuals are estimates (fresh context
  30k tokens, summary 3k) and re-price only the calls a break made expensive. Subagent calls are
  matched to the prompt by time, so a subagent still running when the next prompt is typed is
  counted under that one.
- **Follow-ups:** a zero-install entry point (`uvx`) needs its own decision.

## Impact on other repositories

None.

## Links

ADR 0009 (plugin and doctor), ADR 0010 (saver mode and resume guard).
