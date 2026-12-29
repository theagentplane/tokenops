# TokenOps for Gemini CLI

**Why am I hitting my Gemini CLI limit?** One command names the prompts that cost you the most,
says why, and what to change. Read from your own Gemini CLI chat logs, on your machine, and
answered without a model call, so it uses none of your quota. Same engine as
[TokenOps for Claude Code](../claude-code/README.md).

**Works in:** the Gemini CLI, in a terminal. IDE and app surfaces are not tested yet.

```
/tokenops:doctor

  Why am I hitting my limit?   (last 7 days, 3 sessions, 3 prompts, $0.03 at API list prices)

  Your 3 most expensive prompts  (100% of usage)

  #1  Thu 00:14  fx        "Read test_calc.py and calc.py, then f..."
      #############....... 67% of that day  |  3x your typical prompt
      BIG NEW INPUT  15k new tokens entered the context
  ...
```

## Install

```
git clone -b stable https://github.com/theagentplane/tokenops
gemini extensions install tokenops/integrations/gemini-cli
```

Gemini CLI installs extensions from the root of a repository or from a folder, so this one installs
from a clone. Run these in a terminal, not inside a Gemini CLI session, and answer yes to its questions
about trusting the folder and the extension's hooks. To update, `git -C tokenops pull`, then
`gemini extensions update tokenops`. Then, in Gemini CLI:

| Command | What it does |
|---|---|
| `/tokenops:doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops:doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops:saver on\|off\|status` | Saver mode (below) |
| `/tokenops:saver-eval` | What each saver saved or cost you |
| `/tokenops:send-diagnostics` | Review, then send, why a saver cost you more (below) |
| `/tokenops:prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

The commands are answered by the extension's `BeforeAgent` hook, so they show under Gemini CLI's
"blocked" label and never reach the model. If a command reaches the model instead, the hooks are
off: `/hooks` lists them. Needs Node (which Gemini CLI has) and Python 3.9+; nothing to
`pip install`. From a terminal, `node bin/run.js doctor` in this folder runs the same report.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops:saver on` turns on the hooks' saver features. Off by default; every hook fails open.

- **Resume guard.** Gemini caches your conversation implicitly for a few minutes. After a longer
  break, the next message sends the whole conversation uncached, at about 10x the cached price.
  The guard holds that message once, says what it will cost, and suggests `/compress` or `/clear`
  with a short note. Sending it again goes through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one.
- **Tool policies** (the same ones the TokenOps SDK runs): a tool result over about 8,000 tokens
  is trimmed to its start and end with a note on how to read the rest (`/tokenops:saver trim 4000`
  sets the size, 2,500 or more), and an agent that repeats a call that keeps returning the same
  thing is told so, then stopped.
- **Spend caps.** `/tokenops:saver cap 5` stops the agent once this session has spent $5, at API list prices, even
  in the middle of a run: the tool that is running finishes, every later one is refused, and the agent
  sums up what is done and what is left. Messages are held until you go on with `/tokenops:saver cap +5`
  ($5 more from now) or `/tokenops:saver cap off`.
  - Over a time: `cap 5 day`, `cap 20 week`, or `cap 10 8h` for the next 8 hours.
  - On one thing: `cap 20 week project` for this folder, `cap 5 day model opus` for models named opus.
  - From now, not from the session's start: `cap 10 session now`.
  - You can set several. `/tokenops:saver status` numbers them; `cap off 2` removes one.
- **Unused MCP servers.** `/tokenops:saver set mcp on` (off until you ask) switches off, at a
  session's start, the MCP servers you have set up for 7 days and not called in them. It uses
  `mcp.excluded` in the project's `.gemini/settings.json` (your own `settings.json` when git tracks
  that file or the folder is not trusted). Gemini CLI sends every tool definition with every call,
  so a server you do use is cut to the tools you called, with `includeTools`. Its logs do not say
  when a server fails to start. It takes effect from the next session and tells you what it did.
  `/tokenops:saver mcp` shows what it did and would do, changing nothing; `/tokenops:saver mcp
  restore <name>` (or `all`) turns a server back on, and TokenOps then leaves it alone for 14 days.
  Set another period with `{"mcp": {"unused_days": 14}}` in the settings file.

### Settings, per saver

Savers here: `resume_guard`, `rtk`, `trim`, `loop_guard`, `cap`, `prune`, `mcp`. Each is on unless you turn it off, except that `prune` (hides comments and docstrings in code the agent reads) and `mcp` are off until you ask; `cap` acts once you set an amount.

`/tokenops:saver status` lists them, and `/tokenops:saver set <saver> on|off|ab` changes one, for example
`/tokenops:saver set rtk off`. The settings file is `~/.tokenops/gemini-cli/config.json`; edit it by hand if you prefer:

```json
{"saver": true, "savers": {"rtk": "ab", "trim": "off"}}
```

### What each saver saved or cost you

Set a saver to `ab` and it runs in a random half of your new sessions. `/tokenops:saver-eval` then compares
usage per prompt between the two halves and shows, per saver, the tokens and dollars saved or added,
and how sure that is: under 10 sessions on each side it says the sample is small. It names the savers
that cost you extra. You turn them off with the command it prints; nothing changes by itself.
Usage only: it cannot see whether the work went as well.

## Send diagnostics

If a saver costs you more than it saves, you can help us find out why, without sharing your logs.

1. `/tokenops:send-diagnostics start 7d` starts a window of 1 to 30 days. Work as usual; `stop` ends it early.
2. `/tokenops:send-diagnostics review`, once it has ended (a new session says so, once), shows a
   short table with everything that would be sent: ranges such as "$5-20", each saver's setting and
   result, and where extra cost came from. Never prompts, output, paths, commands or project names.
3. `/tokenops:send-diagnostics send` sends exactly that to a Google Form the TokenOps maintainers run. Or
   `discard` it. Nothing is ever sent by itself, and with `DO_NOT_TRACK` set it refuses to send.

[TELEMETRY.md](../../TELEMETRY.md) lists every field.

## How it reads your usage

Gemini CLI writes each session to `~/.gemini/tmp/<project>/chats/session-*.jsonl`
(`$GEMINI_CLI_HOME/.gemini` if set). Each model response carries `tokens`; a response written
again as its tool calls are added counts once. Gemini counts cached tokens inside `input` and
bills `thoughts` as output; TokenOps prices cached input at the cache-read rate. Subagent sessions
count toward cost but not as your prompts.

- **First message after a break:** 20,000+ uncached input tokens, at least half the conversation,
  more than 5 minutes after the previous call.
- Prices come from TokenOps' price book (`src/tokenops/framework/pricing.py`), dated; see
  `/tokenops:prices`.

## What it runs, reads and stores

- **Runs:** Node (`bin/run.js`) to start Python with the scripts in this folder, standard library
  only, and `rtk rewrite` when saver mode is on and RTK is installed.
- **Reads:** your Gemini CLI chat logs, and `~/.gemini/settings.json` and the installed
  extensions' names to see whether RTK or caveman is already set up.
- **Stores:** saver settings and per-session A/B draws in `~/.tokenops/gemini-cli`
  (`$TOKENOPS_DATA` if set).
- **Sends:** nothing by itself. Only a price refresh you ask for (one GET of LiteLLM's public price
  file), and diagnostics you reviewed and sent with `/tokenops:send-diagnostics send`.

## Development

The `tokenops_core` folder here is generated from `integrations/core`: edit the core, then run
`python scripts/sync-agent-plugins.py`. Tests: `python -m pytest tests/gemini_cli`.
