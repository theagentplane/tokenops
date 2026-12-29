# TokenOps for Qwen Code

**Why am I hitting my limit?** One command names the prompts that cost you the most, says why,
and what to change. Read from your own Qwen Code chat logs, on your machine, and answered without
a model call. Same engine as [TokenOps for Claude Code](../claude-code/README.md).

**Works in:** the Qwen Code CLI, in a terminal. IDE and app surfaces are not tested yet.

## Install

```
git clone -b stable https://github.com/theagentplane/tokenops
qwen extensions install tokenops/integrations/qwen-code
```

Qwen Code installs extensions from the root of a repository or from a folder, so this one installs
from a clone. Run these in a terminal (PowerShell is fine), then restart Qwen Code. To update,
`git -C tokenops pull`, then `qwen extensions update tokenops`. Then, in Qwen Code:

| Command | What it does |
|---|---|
| `/tokenops:doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops:doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops:saver on\|off\|status` | Saver mode (below) |
| `/tokenops:saver-eval` | What each saver saved or cost you |
| `/tokenops:send-diagnostics` | Review, then send, why a saver cost you more (below) |
| `/tokenops:prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

The extension's `UserPromptSubmit` hook answers the commands, so the report shows as a blocked
prompt and never reaches the model. If a command does reach the model, the hooks are off: `/hooks`
lists them. Needs Node (which Qwen Code has) and Python 3.9+; nothing to `pip install`. From a
terminal, `node bin/run.js doctor` in this folder runs the same report.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops:saver on` turns on the hooks' saver features. Off by default; every hook fails open.

- **Resume guard.** After a break longer than the prompt cache lasts, the next message sends the
  whole conversation uncached. The guard holds that message once, says what it will cost, and
  suggests a cheaper move. Sending it again goes through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one. Your own
  permission rules still decide whether the command runs.
- **Output trim.** A tool result over about 8,000 tokens is cut to its start and end, with a note
  on how to read the rest. Qwen Code already cuts shell output at about 25,000 characters, just
  under that size, so for shell output set a smaller one: `/tokenops:saver trim 3000` (2,500 or
  more; `trim off` turns it off).
- **Loop guard.** An agent that repeats a call that keeps returning the same thing is told so, then
  stopped.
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
  `mcp.excluded` in the project's `.qwen/settings.json` (your own `settings.json` when git tracks
  that file). Its logs do not say when a server fails to start, so only unused servers are found. It
  takes effect from the next session and tells you what it did. `/tokenops:saver mcp` shows what it
  did and would do, changing nothing; `/tokenops:saver mcp restore <name>` (or `all`) turns a server
  back on, and TokenOps then leaves it alone for 14 days. Set another period with `{"mcp":
  {"unused_days": 14}}` in the settings file.

### Settings, per saver

Savers here: `resume_guard`, `rtk`, `trim`, `loop_guard`, `cap`, `prune`, `mcp`. Each is on unless you turn it off, except that `prune` (hides comments and docstrings in code the agent reads) and `mcp` are off until you ask; `cap` acts once you set an amount.

`/tokenops:saver status` lists them, and `/tokenops:saver set <saver> on|off|ab` changes one, for example
`/tokenops:saver set rtk off`. The settings file is `~/.tokenops/qwen-code/config.json`; edit it by hand if you prefer:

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

Qwen Code writes each session to `~/.qwen/projects/<project>/chats/<session id>.jsonl`
(`$QWEN_HOME`, or `$QWEN_RUNTIME_DIR`, if set). Each `assistant` record is one model call with
`usageMetadata`; cached tokens are inside `promptTokenCount` and are priced at the cache-read rate.
Subagent calls count toward cost but not as your prompts.

Models that are not in TokenOps' price book (Qwen's own among them) are priced as Claude Sonnet
5.5, so read the dollars as where your usage goes, not as a bill.

## What it runs, reads and stores

- **Runs:** Node (`bin/run.js`) to start Python with the scripts in this folder, standard library
  only, and `rtk rewrite` when saver mode is on and RTK is installed.
- **Reads:** your Qwen Code chat logs, and `~/.qwen/settings.json` and the installed extensions'
  names to see whether RTK or caveman is already set up.
- **Stores:** saver settings, what the savers did and per-session A/B draws in
  `~/.tokenops/qwen-code` (`$TOKENOPS_DATA` if set).
- **Sends:** nothing by itself. Only a price refresh you ask for (one GET of LiteLLM's public price
  file), and diagnostics you reviewed and sent with `/tokenops:send-diagnostics send`.

## Development

The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/qwen_code`.
