# TokenOps for Pi

**Why am I hitting my limit?** One command names the prompts that cost you the most, says why,
and what to change. Read from your own Pi session files, on your machine, and answered without a
model call. Same engine as [TokenOps for Claude Code](../claude-code/README.md).

**Works in:** the Pi CLI, in a terminal. IDE and app surfaces are not tested yet.

## Install

```
git clone -b stable https://github.com/theagentplane/tokenops
pi install ./tokenops/integrations/pi
```

Pi installs a git package from the root of a repository, so this one installs from a clone; keep
the folder, Pi loads the extension from it. Run these in a terminal (PowerShell is fine), then
restart Pi. To update, `git -C tokenops pull` and restart. Then, in Pi:

| Command | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-saver on\|off\|status` | Saver mode (below) |
| `/tokenops-saver-eval` | What each saver saved or cost you |
| `/tokenops-send-diagnostics` | Review, then send, why a saver cost you more (below) |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

The report is shown as a session entry that Pi does not send to the model. Needs Python 3.9+ on
PATH (`py -3` on Windows); nothing to `pip install`. From a terminal,
`python scripts/tokenops_cli.py doctor` in this folder runs the same report.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops-saver on` turns on the extension's saver features. Off by default; every event fails open,
and with saver mode off the extension starts no Python for them.

- **Resume guard.** After a break longer than the prompt cache lasts, the next message sends the
  whole conversation uncached. The guard holds that message once, says what it will cost, and
  suggests `/compact` or `/new`. Sending it again goes through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one. With
  Pi's optional `powershell` tool, only plain calls of programs such as `git` are rewritten.
- **Tool policies** (the same ones the TokenOps SDK runs): a tool result over about 8,000 tokens is
  trimmed to its start and end with a note on how to read the rest (`/tokenops-saver trim 4000` sets
  the size, 2,500 or more), and an agent that repeats a call that keeps returning the same thing is
  told so, then stopped.
- **Spend caps.** `/tokenops-saver cap 5` stops the agent once this session has spent $5, at API list prices, even
  in the middle of a run: the tool that is running finishes, every later one is refused, and the agent
  sums up what is done and what is left. Messages are held until you go on with `/tokenops-saver cap +5`
  ($5 more from now) or `/tokenops-saver cap off`.
  - Over a time: `cap 5 day`, `cap 20 week`, or `cap 10 8h` for the next 8 hours.
  - On one thing: `cap 20 week project` for this folder, `cap 5 day model opus` for models named opus.
  - From now, not from the session's start: `cap 10 session now`.
  - You can set several. `/tokenops-saver status` numbers them; `cap off 2` removes one.

Calls that a Pi codemode script makes are left alone, except at a spend cap, and so are messages that steer a running turn.

### Settings, per saver

Savers here: `resume_guard`, `rtk`, `trim`, `loop_guard`, `cap`, `prune`. Each is on unless you turn it off, except that `prune` (hides comments and docstrings in code the agent reads) is off until you ask; `cap` acts once you set an amount.

`/tokenops-saver status` lists them, and `/tokenops-saver set <saver> on|off|ab` changes one, for example
`/tokenops-saver set rtk off`. The settings file is `~/.tokenops/pi/config.json`; edit it by hand if you prefer:

```json
{"saver": true, "savers": {"rtk": "ab", "trim": "off"}}
```

### What each saver saved or cost you

Set a saver to `ab` and it runs in a random half of your new sessions. `/tokenops-saver-eval` then compares
usage per prompt between the two halves and shows, per saver, the tokens and dollars saved or added,
and how sure that is: under 10 sessions on each side it says the sample is small. It names the savers
that cost you extra. You turn them off with the command it prints; nothing changes by itself.
Usage only: it cannot see whether the work went as well.

## Send diagnostics

If a saver costs you more than it saves, you can help us find out why, without sharing your logs.

1. `/tokenops-send-diagnostics start 7d` starts a window of 1 to 30 days. Work as usual; `stop` ends it early.
2. `/tokenops-send-diagnostics review`, once it has ended (a new session says so, once), shows a
   short table with everything that would be sent: ranges such as "$5-20", each saver's setting and
   result, and where extra cost came from. Never prompts, output, paths, commands or project names.
3. `/tokenops-send-diagnostics send` sends exactly that to a Google Form the TokenOps maintainers run. Or
   `discard` it. Nothing is ever sent by itself, and with `DO_NOT_TRACK` set it refuses to send.

[TELEMETRY.md](../../TELEMETRY.md) lists every field.

## How it reads your usage

Pi writes each session to `~/.pi/agent/sessions/<project>/<time>_<id>.jsonl`
(`$PI_CODING_AGENT_DIR`, or `$PI_CODING_AGENT_SESSION_DIR`, if set). Each assistant message is one
model call with `usage` {input, output, cacheRead, cacheWrite}. Branches you left were paid for
too, so they count; entries a forked session copied from its parent count once.

Pi runs any provider. Models in TokenOps' price book (Claude, GPT, Gemini) are priced at their list
prices; others, local models among them, are priced as Claude Sonnet 5.5, so read the dollars as
where your usage goes, not as a bill.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only, from `index.js`; and
  `rtk rewrite` when saver mode is on and RTK is installed.
- **Reads:** your Pi session files, and Pi's `settings.json` and extension names to see whether RTK
  or caveman is already set up.
- **Stores:** saver settings, per-session A/B draws, refreshed prices and reminders in `~/.tokenops/pi` (`$TOKENOPS_DATA` if set).
- **Sends:** nothing by itself. Only a price refresh you ask for (one GET of LiteLLM's public price
  file), and diagnostics you reviewed and sent with `/tokenops-send-diagnostics send`.

## Development

The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/pi`.
