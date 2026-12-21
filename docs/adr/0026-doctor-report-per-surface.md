# 0026. The doctor report puts the answer first and is written as ANSI text or Markdown, per surface

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-20 |
| Deciders | Susheem Koul |

## Context

The doctor printed one 98-column monospace text block on every surface. In Claude Code, Codex,
Copilot and Cursor the model then copied it into a code block (`--color never`), so the user saw
no colour and no links, and the advice started about 38 lines down, after the prompts and sessions.
Hook-delivered surfaces (Antigravity, Gemini CLI, Qwen Code, Pi) show the text as it is; the
Antigravity App shows it in a proportional font, where aligned bars break. Users had no way from
the report to tell us when it was wrong.

Chat panels render Markdown but not ANSI escape codes. Terminals render ANSI but show Markdown as
raw text.

## Options considered

### Option A: ANSI with an ASCII fallback everywhere

- Good: one layout.
- Bad: chat panels show escape codes as junk or strip them, so colour is lost where most users
  run the doctor.

### Option B: one layout model, two writers

The report is built once (`layout.Report`) and written as terminal text (ANSI colour on a TTY,
ASCII when the console is not UTF-8) or as Markdown, chosen per surface.

- Good: each surface gets what it can render; the content and order are shared.
- Bad: two writers to keep in step.

## Decision

We will build the report once and write it per surface (Option B), chosen by
`doctor --format auto|ansi|text|plain|markdown`. `auto` gives ANSI in a terminal (plain text with
`NO_COLOR`), else the surface's `Surface.report`: `markdown` where the model shows the report
(Claude Code, Codex, Copilot, Cursor, opencode), `text` where a hook shows it in a terminal (Gemini
CLI, Qwen Code, Pi). Antigravity's hook picks by where the transcript is: `markdown` in the App and
IDE, sent as a system message's `user_markdown` (shown to the user, never read by the model); `text`
in the CLI, whose screen is monospace and shows nothing for `user_markdown` (agy 1.6.1); `plain` (no
box, columns or bars) when the surface is unknown. `TOKENOPS_AGY_REPORT` overrides it. The
standalone CLI writes text into a pipe. `--color always|never` keeps working and picks `ansi` or
`text`.

Every format has the same order: headline, three key figures (usage, biggest cause, most
expensive prompt), the change to make first, the other changes, then the details (prompts,
sessions, where usage goes), then sharing, saver mode, a "Report an issue" link and a Slack link. The issue link opens
a GitHub issue form (`.github/ISSUE_TEMPLATE/doctor_report.yml`) prefilled with the agent, plugin
version and OS only; nothing is sent until the user submits it.

## Consequences

- **Good:** the answer is in the first lines everywhere; chat agents show tables and links; the
  model no longer re-types a code block, and adds nothing after the report.
- **Bad or risky:** what each chat panel renders (tables, emoji) was checked live per surface
  in the PR; a new surface must set `Surface.report`.
- The Codex CLI prints a heading's `###` and `<br>` as they are, so Codex sets
  `Surface.md_headings = False`: bold lines and ` · ` instead, in Codex only (card b34).
- **Follow-ups:** if a hook surface shows ANSI (Gemini, Qwen, Pi in a terminal), it can switch to
  `ansi`.

## Impact on other repositories

None.

## Links

ADR 0013 (shared doctor core), ADR 0023 (checks across calls), board cards b31 and s27.
