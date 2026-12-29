# TokenOps for Antigravity

**Why am I hitting my Antigravity limit?** One command names the prompts that cost you the most,
says why, and what to change. Read from your own `agy` transcripts, on your machine, and answered
without a model call, so it uses none of your quota. Same engine as
[TokenOps for Claude Code](../claude-code/README.md).

**Works in:** the Antigravity CLI (`agy`), the Antigravity App (2.42) and the Antigravity IDE (2.10),
tested on Windows. All three load plugins from `~/.gemini/config/plugins`, so one install covers them,
and all three run the plugin's hooks. The doctor reads the CLI's chats (`~/.gemini/antigravity-cli`)
and the App's and IDE's (`~/.gemini/antigravity`) together; a prompt from the App or IDE is labelled
with its workspace folder, or `app/ide`. In the App and IDE, picking `/doctor` from the menu works as
well as typing `/tokenops:doctor`.

```
/tokenops:doctor

  Why am I hitting my limit?   (last 7 days, 6 sessions, 6 prompts, $0.11 at API list prices)

  Your 3 most expensive prompts  (56% of usage)

  #1  Thu 00:16  fx        "Read test_calc.py and calc.py, then f..."
      #####............... 25% of that day  |  2x your typical prompt
      BIG NEW INPUT  15k new tokens entered the context
  ...
```

## Install

```
agy plugin install https://github.com/theagentplane/tokenops/tree/stable/integrations/antigravity
```

Run it in a terminal, not inside an agy session: agy, the App and the IDE load plugin hooks when they
start, so restart any that are open. To update, run the same command again. (Or, from a clone: `agy plugin install integrations/antigravity`.) Then, in Antigravity:

| Command | What it does |
|---|---|
| `/tokenops:doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops:doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops:saver on\|off\|status` | Saver mode (below) |
| `/tokenops:saver-eval` | What each saver saved or cost you |
| `/tokenops:send-diagnostics` | Review, then send, why a saver cost you more (below) |
| `/tokenops:prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

agy plugins ship skills, not slash commands, so the commands are skills (`doctor`, `saver`, `prices`);
agy names a plugin's skill `<plugin>:<skill>`, so they read as in Claude Code and Gemini CLI. The plugin's
`PreInvocation` hook answers them before the model is called and ends the turn (so `agy -p` prints
nothing for them: use them in a normal session). Needs Python 3.9+;
nothing to `pip install`. From a terminal, `python scripts/tokenops_cli.py doctor` in this folder
runs the same report.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops:saver on` turns on the hooks' saver features. Off by default; every hook fails open.

- **Resume guard.** Gemini caches your conversation implicitly for a few minutes. After a longer
  break, the next message sends the whole conversation uncached, at about 10x the cached price.
  The guard stops that turn once, says what it will cost, and suggests `/compact` or `/new` with a
  short note. Sending it again goes through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, `run_command` calls are
  rewritten to their compact RTK form, except file reads, diffs and the test run after a failing
  one. agy still asks for permission as usual.
- **Spend caps.** `/tokenops:saver cap 5` stops the agent once this session has spent $5, at API list prices, even
  in the middle of a run: the tool that is running finishes, every later one is refused, and the agent
  sums up what is done and what is left. Messages are held until you go on with `/tokenops:saver cap +5`
  ($5 more from now) or `/tokenops:saver cap off`.
  - Over a time: `cap 5 day`, `cap 20 week`, or `cap 10 8h` for the next 8 hours.
  - On one thing: `cap 20 week project` for this folder, `cap 5 day model opus` for models named opus.
  - From now, not from the session's start: `cap 10 session now`.
  - You can set several. `/tokenops:saver status` numbers them; `cap off 2` removes one.
- agy's hooks do not see a tool's output, so the output trim and the loop guard do not run
  in Antigravity.
- **Unused MCP servers.** `/tokenops:saver set mcp on` (off until you ask) switches off, at a
  session's start, the MCP servers you have set up for 7 days and not called in them. It uses `agy
  mcp disable`, so it covers every project. Antigravity shows nothing at a session's start, so the
  next TokenOps command tells you what changed. Its logs do not say when a server fails to start. It
  takes effect from the next session and tells you what it did. `/tokenops:saver mcp` shows what it
  did and would do, changing nothing; `/tokenops:saver mcp restore <name>` (or `all`) turns a server
  back on, and TokenOps then leaves it alone for 14 days. Set another period with `{"mcp":
  {"unused_days": 14}}` in the settings file.

### Settings, per saver

Savers here: `resume_guard`, `rtk`, `cap`, `mcp`. Each is on unless you turn it off, except that `mcp` is off until you ask; `cap` acts once you set an amount.

`/tokenops:saver status` lists them, and `/tokenops:saver set <saver> on|off|ab` changes one, for example
`/tokenops:saver set rtk off`. The settings file is `config.json` in the plugin's data folder
(`$PLUGIN_DATA`, else `~/.tokenops/antigravity`); edit it by hand if you prefer:

```json
{"saver": true, "savers": {"rtk": "ab", "resume_guard": "off"}}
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
2. `/tokenops:send-diagnostics review`, once it has ended (the next TokenOps command you run says so), shows a
   short table with everything that would be sent: ranges such as "$5-20", each saver's setting and
   result, and where extra cost came from. Never prompts, output, paths, commands or project names.
3. `/tokenops:send-diagnostics send` sends exactly that to a Google Form the TokenOps maintainers run. Or
   `discard` it. Nothing is ever sent by itself, and with `DO_NOT_TRACK` set it refuses to send.

[TELEMETRY.md](../../TELEMETRY.md) lists every field.

## How it reads your usage

agy writes each conversation to
`~/.gemini/antigravity-cli/brain/<id>/.system_generated/logs/transcript_full.jsonl`. Each
`PLANNER_RESPONSE` step is a model call with uncached input, cached input and output tokens; the
tool results follow as steps of their own. `history.jsonl` names the workspace of interactive
conversations; others show as `agy`.

- **First message after a break:** 20,000+ uncached input tokens, at least half the conversation,
  more than 5 minutes after the previous call.
- Prices come from TokenOps' price book (`src/tokenops/framework/pricing.py`), dated; see
  `/tokenops:prices`. A model name with an effort suffix (`gemini-4-hydrogen-low`) is priced as
  its base model.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only, and `rtk rewrite` when
  saver mode is on and RTK is installed.
- **Reads:** your agy transcripts and `history.jsonl`, and the names of installed agy plugins to
  see whether RTK or caveman is already set up.
- **Stores:** saver settings and per-session A/B draws in the plugin's data folder
  (`$PLUGIN_DATA`, else `~/.tokenops/antigravity`).
- **Sends:** nothing by itself. Only a price refresh you ask for (one GET of LiteLLM's public price
  file), and diagnostics you reviewed and sent with `/tokenops:send-diagnostics send`.

## Development

The `tokenops_core` folder here is generated from `integrations/core`: edit the core, then run
`python scripts/sync-agent-plugins.py`. Tests: `python -m pytest tests/antigravity`. Check the
plugin with `agy plugin validate --strict integrations/antigravity`.
