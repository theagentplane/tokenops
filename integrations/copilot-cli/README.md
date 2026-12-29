# TokenOps for GitHub Copilot CLI

**Why am I hitting my Copilot limit?** One skill names the prompts that cost you the most, says
why, and what to change. Read from your own Copilot CLI session logs, on your machine. Same
engine as [TokenOps for Claude Code](../claude-code/README.md).

**Works in:** the GitHub Copilot CLI, in a terminal. IDE and app surfaces are not tested yet.

```
/tokenops-doctor

  Why am I hitting my limit?   (last 30 days, 9 sessions, 9 prompts, 2.1 AI credits ($0.02) as Copilot billed it)

  Your 3 most expensive prompts  (78% of usage)

  #1  Fri 01:37  shop-api  "Run the tests and fix the failing one..."
      ███████░░░░░░░░░░░░░ 33% of that day  |  2x your typical prompt
      BIG NEW INPUT  24k new tokens entered the context
  ...
```

## Install

```
copilot plugin marketplace add theagentplane/tokenops#stable
copilot plugin install tokenops@tokenops
```

Run these in a terminal (PowerShell is fine), then restart Copilot CLI. To update,
`copilot plugin update tokenops`. Then, in Copilot CLI:

| Skill | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-saver on\|off\|status` | Saver mode (below) |
| `/tokenops-saver-eval` | What each saver saved or cost you |
| `/tokenops-send-diagnostics` | Review, then send, why a saver cost you more (below) |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

Copilot CLI plugins ship skills, not commands, so the model runs the report with one shell
command and shows it (one short model turn). The first time, Copilot asks to allow running a
file in the plugin's folder: allow it. Needs Python 3.9+; nothing to `pip install`. On Windows
the skills and hooks start Python through `bin\tokenops.cmd`, which finds a real `python.exe`
and skips the Microsoft Store alias. From a terminal, `python scripts/tokenops_cli.py doctor` in
this folder runs the same report.

## In VS Code

The same install covers Copilot Chat in VS Code. Its Copilot agent runs on the Copilot CLI engine, so
VS Code finds the plugin by itself and writes its chats to the same `~/.copilot/session-state` folder.
Open a new chat after installing. `/tokenops-doctor` adds up your VS Code and terminal sessions together,
and saver mode works in both.

- VS Code asks before it runs a command RTK rewrote (`rtk git status`), even where it runs the plain
  command without asking. If that is too many prompts, `/tokenops-saver set rtk off`.
- Chats on VS Code's older *Local* agent are not counted: VS Code keeps those elsewhere and does not
  save the cached tokens or every model call of a prompt.

Checked on VS Code 1.148 on Windows.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops-saver on` turns on the hooks' saver features. Off by default; every hook fails open
(a `preToolUse` hook always exits 0, since a failing one would deny the tool).

- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one. In
  PowerShell only plain calls of programs such as `git` or `npm` are rewritten, never cmdlets.
  The rewrite only changes the command: your own permission rules still decide whether it runs.
- **Tool policies** (the same ones the TokenOps SDK runs): a tool result over about 8,000 tokens
  is trimmed to its start and end with a note on how to read the rest (`/tokenops-saver trim 4000`
  sets the size, 2,500 or more), and an agent that repeats
  a call that keeps returning the same thing is told so.
- Copilot CLI ignores what a command hook answers to `userPromptSubmitted`, so it cannot hold a
  prompt: the resume guard does not run here.
- **Spend caps.** `/tokenops-saver cap 5` refuses every tool call once this session has spent $5, at API
  list prices, even in the middle of a run, and has Copilot sum up what is done and what is left. Your
  messages still reach the model, one call each. `/tokenops-saver cap +5` goes on ($5 more from now),
  `/tokenops-saver cap off` removes it. Also `cap 5 day`, `cap 20 week project`, `cap 5 day model opus`,
  `cap 10 8h` (the next 8 hours) and `cap 10 session now`; you can set several.
- **Unused MCP servers.** `/tokenops-saver set mcp on` (off until you ask) switches off, at a
  session's start, the MCP servers you have set up for 7 days and not called in them. It uses
  `copilot mcp disable`, so it covers every project. Copilot CLI shows nothing at a session's start,
  so the next TokenOps command tells you what changed. Its logs do not say when a server fails to
  start. It takes effect from the next session and tells you what it did. `/tokenops-saver mcp`
  shows what it did and would do, changing nothing; `/tokenops-saver mcp restore <name>` (or `all`)
  turns a server back on, and TokenOps then leaves it alone for 14 days. Set another period with
  `{"mcp": {"unused_days": 14}}` in the settings file.

### Settings, per saver

Savers here: `rtk`, `trim`, `loop_guard`, `cap`, `prune`, `mcp`. Each is on unless you turn it off, except that `prune` (hides comments and docstrings in code the agent reads) and `mcp` are off until you ask.

`/tokenops-saver status` lists them, and `/tokenops-saver set <saver> on|off|ab` changes one, for example
`/tokenops-saver set rtk off`. The settings file is `~/.tokenops/copilot-cli/config.json`; edit it by hand if you prefer:

```json
{"saver": true, "savers": {"rtk": "ab", "trim": "off"}}
```

### What each saver saved or cost you

Set a saver to `ab` and it runs in a random half of your new sessions. `/tokenops-saver-eval` then compares
usage per prompt between the two halves and shows, per saver, the tokens and dollars saved or added,
and how sure that is: under 10 sessions on each side it says the sample is small. It names the savers
that cost you extra. It then asks before it turns any off; nothing changes by itself.
Usage only: it cannot see whether the work went as well.

## Send diagnostics

If a saver costs you more than it saves, you can help us find out why, without sharing your logs.

1. `/tokenops-send-diagnostics start 7d` starts a window of 1 to 30 days. Work as usual; `stop` ends it early.
2. `/tokenops-send-diagnostics review`, once it has ended (the next TokenOps command you run says so), shows a
   short table with everything that would be sent: ranges such as "$5-20", each saver's setting and
   result, and where extra cost came from. Never prompts, output, paths, commands or project names.
3. `/tokenops-send-diagnostics send` sends exactly that to a Google Form the TokenOps maintainers run. Or
   `discard` it. Nothing is ever sent by itself, and with `DO_NOT_TRACK` set it refuses to send.

[TELEMETRY.md](../../TELEMETRY.md) lists every field.

## How it reads your usage

Copilot CLI, and Copilot Chat in VS Code, write each session to
`~/.copilot/session-state/<session id>/events.jsonl`
(`$COPILOT_HOME` if set). Each `session.usage_record` event is one model call with `model`,
`inputTokens` (cached included), `cacheReadTokens`, `cacheWriteTokens` and `outputTokens`
(reasoning included). Typed prompts are the `user.message` events. Calls made by a subagent
count toward cost but not as your prompts.

Copilot bills AI credits (one is $0.01), and each `session.usage_record` says what that call
was billed: `copilotUsage.totalNanoAiu`, with the rate per token type in `tokenDetails`. The
report shows those credits, and prices the rest of the analysis (breaks, re-reading, what
`/compact` would have saved) at the rates Copilot billed. A call whose record has no credits, or
whose `aiCreditsStatus` is not `complete`, is priced at the API list price of its model (Claude,
GPT and Gemini models are in the price book; others are priced as Claude Sonnet 5.5), and the
report says how many calls that was.

The credits are what Copilot recorded on your machine, not your GitHub bill. Your plan's monthly
allowance is not in the log, and in December 2026 the log billed MAI Code 2 Flash at twice the
promotional price GitHub lists for it until May 2027.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only; and `rtk rewrite`
  when saver mode is on and RTK is installed.
- **Reads:** your Copilot CLI session logs, and `~/.copilot` (installed plugins, hooks,
  settings) to see whether RTK or caveman is already set up.
- **Stores:** saver settings and per-session A/B draws in `~/.tokenops/copilot-cli`
  (`$TOKENOPS_DATA` if set).
- **Sends:** nothing by itself. Only a price refresh you ask for (one GET of LiteLLM's public price
  file), and diagnostics you reviewed and sent with `/tokenops-send-diagnostics send`.

## Development

`copilot --plugin-dir integrations/copilot-cli` runs Copilot CLI with this folder as a plugin.
The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/copilot_cli`.
