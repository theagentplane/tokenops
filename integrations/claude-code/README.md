# TokenOps for Claude Code

**Why am I hitting my limit?** One command names the prompts that cost you the most, says why,
and what to change. Read from your own session logs, on your machine.

**Works in:** the Claude Code CLI, the Claude desktop app (Code tab) and the VS Code extension.
JetBrains is not tested yet.

```
/tokenops:doctor

  Why am I hitting my limit?   (last 7 days, 12 sessions, 304 prompts, $235 at API list prices)

  37% of your Claude usage went to the first message after a break.
  39 times the cache had expired, so Claude reloaded the whole conversation.
  /compact before you step away would have saved ~31%.

  Your 3 most expensive prompts  (9% of usage)

  #2  Wed 21:56  project B  (prompt hidden)
      █████████░░░░░░░░░░░ 44% of that 5-hour window  |  24x your typical prompt
      CACHE EXPIRED  away 4h 45m, past the 1h cache: one call re-wrote your
                     whole 965k-token conversation to the cache at 2x the input price
      1 model call, paid $7.41  ->  /compact before leaving ~$0.52 (14x less) | /clear + note ~$0.27
  ...
  Where your usage goes
     41%  Re-reading context every call
     37%  First message after a break (cache reloaded)
     12%  Claude's output
     11%  Caching new context

  What to change
    1. Re-reading is 41%: every call reads the whole conversation again ... Use /clear when you
       switch to an unrelated task.
    2. Output is 12% of your usage, so a terse-output tool like caveman can save at most that ...
```

## Install

In Claude Code:

```
/plugin marketplace add theagentplane/tokenops#stable
/plugin install tokenops@tokenops
```

Then run `/tokenops:doctor` (last 7 days; `/tokenops:doctor 30` for 30). Needs Python 3.9+ on
your PATH; nothing to `pip install`.

To update, in a terminal, then restart Claude Code:

```
claude plugin marketplace update tokenops
claude plugin update tokenops@tokenops
```

Or, without installing anything, from any terminal with [uv](https://docs.astral.sh/uv/):

```
uvx tokenops doctor
```

(The `tokenops` package on PyPI is this CLI; the agent governance library is `agent-tokenops`.)

## Reading the report

- **Prompts.** One prompt you type can make many model calls (tool use, subagents). They are all
  counted under the prompt that started them. The doctor shows the 3 most expensive prompts,
  with the project they were typed in.
- **Tokens** are the size of the whole conversation that one call sent, not a sum over calls.
  Models with a 1M-token context can carry a conversation that long.
- **CACHE EXPIRED** means the call came more than the cache lifetime (1 hour on a Claude plan,
  5 minutes with an API key) after the previous one, and wrote most of the conversation to the
  cache again at the cache-write price. The headline and the "First message after a break" row are
  the same number: the cache writes of those calls.
- **5-hour windows** are estimated from your first prompt in each, not read from Anthropic's
  meter. The cheaper costs are estimates: only the calls a break made expensive are re-priced.
- **Share yours.** The report ends with a short summary you can paste as is: what saver mode saved
  you (or your headline share, until it has saved a cent) and your top cause. No prompts, project
  names or paths. `/tokenops:doctor --card` also writes it as a small SVG picture. The saving counts
  only tokens trimmed from tool results, once each at the input price, so it is a floor.
- **Sharing a screenshot?** From a terminal, `uvx tokenops doctor --redact` hides your prompts and
  project names ("project A", "project B").

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops:saver on` lets TokenOps act on what the doctor finds. Off by default; every hook
fails open.

- **Resume guard.** After a break longer than the cache lifetime, your next message re-reads the
  whole conversation at the cache-write price. The guard holds that message once:

  ```
  TokenOps: this session's cache expired (1.5 h since the last reply). Sending now re-reads
  433k tokens at the cache-write price: about $3.47 API-equivalent, against $0.09 while the
  cache was warm.
    - Send the same message again to continue anyway.
    - Or run /compact first: it keeps the gist in far fewer tokens.
    - Or /clear and paste a 3-line summary of where you were (cheapest).
  ```

  It only acts when the context is at least 50k tokens (`TOKENOPS_GUARD_MIN_TOKENS`).
  It never holds a message no person typed, since nobody would send it again: briefs and relays
  other programs send (tagged), cloud sessions, `claude -p` and the Agent SDK, background tasks
  reporting back. What you type, at the keyboard or over Remote Control, is still held once. Set
  `TOKENOPS_AUTOMATED=1` in the environment of any other scheduled or scripted run.

- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands Claude runs
  are rewritten to their compact RTK form (`git status` -> `rtk git status`), using RTK's own
  `rtk rewrite`. File reads (`cat`, `head`, `sed -n`), `git diff`/`git show`, and the next test run
  after a failing one stay verbatim, because Claude needs that output exactly. If RTK's own hook
  is installed, smart RTK stays off so nothing is rewritten twice: remove RTK's hook from your
  Claude Code settings to let TokenOps decide.

- **Output trim.** A shell or MCP result over about 8,000 tokens is cut to its start and end, with
  a note on how to read the rest. Claude Code already cuts shell output at about 30,000
  characters, just under that size, so for shell output set a smaller one:
  `/tokenops:saver trim 4000` (2,500 or more; `trim off` turns it off). File reads are left whole,
  since Claude Code numbers their lines: after a huge one Claude is told to read less next time.
- **Loop guard.** When Claude repeats a call that keeps returning the same thing it is told so,
  then its turn is stopped.
- **Spend caps.** `/tokenops:saver cap 5` stops the agent once this session has spent $5, at API list prices, even
  in the middle of a run: the tool that is running finishes, every later one is refused, and the agent
  sums up what is done and what is left. Messages are held until you go on with `/tokenops:saver cap +5`
  ($5 more from now) or `/tokenops:saver cap off`.
  - Over a time: `cap 5 day`, `cap 20 week`, or `cap 10 8h` for the next 8 hours.
  - On one thing: `cap 20 week project` for this folder, `cap 5 day model opus` for models named opus.
  - From now, not from the session's start: `cap 10 session now`.
  - You can set several. `/tokenops:saver status` numbers them; `cap off 2` removes one.

`/tokenops:saver off` turns it all off.

- **Unused MCP servers.** `/tokenops:saver set mcp on` (off until you ask) switches off, at a
  session's start, the MCP servers you have set up for 7 days and not called in them. It uses
  `deniedMcpServers` in `~/.claude/settings.json`, so it covers every project and the server no
  longer shows in `/mcp`. It also switches off a server whose last 10 starts all failed, and says
  why. Plugin servers, and connectors the desktop app adds to its own sessions, are not covered. Claude
  Code may then say a server is "blocked by enterprise policy": that is its wording for this list. It
  takes effect from the next session and tells you what it did. `/tokenops:saver mcp` shows what it
  did and would do, changing nothing; `/tokenops:saver mcp restore <name>` (or `all`) turns a server
  back on, and TokenOps then leaves it alone for 14 days. Set another period with `{"mcp":
  {"unused_days": 14}}` in the settings file.

### Settings, per saver

Savers here: `resume_guard`, `rtk`, `trim`, `loop_guard`, `cap`, `prune`, `caveman`, `mcp`, `keepwarm`, `skills`. Each is on unless you turn it off, except that `prune`, `caveman`, `mcp`, `keepwarm` and `skills` are off until you ask; `cap` acts once you set an amount.

`/tokenops:saver status` lists them, and `/tokenops:saver set <saver> on|off|ab` changes one, for example
`/tokenops:saver set rtk off`. The settings file is `~/.tokenops/claude-code/config.json`; edit it by hand if you prefer:

```json
{"saver": true, "savers": {"rtk": "ab", "trim": "off"}}
```

`prune` hides comments and docstrings in code Claude reads. `caveman` loads the rules of
[caveman](https://github.com/JuliusBrussee/caveman) at session start, if you have it installed; set its own
default to off (`"defaultMode": "off"` in its config file, or `CAVEMAN_DEFAULT_MODE=off`) so the
setting here decides.

### What each saver saved or cost you

Set a saver to `ab` and it runs in a random half of your new sessions. `/tokenops:saver-eval` then compares
usage per prompt between the two halves and shows, per saver, the tokens and dollars saved or added,
and how sure that is: under 10 sessions on each side it says the sample is small. It names the savers
that cost you extra. It then asks before it turns any off; nothing changes by itself.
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

## Prices

Prices ship with the plugin, dated. `/tokenops:prices` shows how old they are. The doctor
reminds you when they are 7 days old, then at 15, 30, 45 days and every 15 days after, once each.

- `/tokenops:prices refresh` fetches the latest list prices once from
  [LiteLLM's public price list](https://github.com/BerriAI/litellm) and keeps them in the plugin's
  data folder.
- `/tokenops:prices auto on` refreshes them whenever they are a day old, when you run the doctor.
  Off by default.

## How it reads your usage

Claude Code writes every model response to `~/.claude/projects/*/*.jsonl`, often on several
lines with the same message id. The doctor keeps the last line per response, includes subagent
transcripts, counts a response once even when a forked session copies it, and prices each response at Anthropic's list rates: input, output, cache reads,
and cache writes (1.25x input for the 5-minute cache, 2x for the 1-hour cache). Prices come from
TokenOps' price book (`src/tokenops/framework/pricing.py`).

- **First message after a break:** a cache write of 20,000+ tokens, at least half the conversation,
  more than the cache lifetime after the previous call. The cache had expired, so the whole
  conversation was written again.
- **Re-reading context:** cache reads. Every call reads the conversation again.
- **Caveman and RTK advice** is a ceiling from your own usage mix (what share is output, what
  share of tool output came from shell commands RTK compacts), not a measured A/B.

On a Claude plan the dollar figures are API-equivalent: they show your share of usage, not a
bill.

## What it runs, reads and stores

- **Runs:** `python3` (or `python`) with the scripts in this folder, standard library only. With
  Saver mode on and [RTK](https://github.com/rtk-ai/rtk) installed, it also runs `rtk rewrite
  <command>` to ask RTK how it would compact a shell command. Nothing else.
- **Reads:** your Claude Code session logs (`~/.claude/projects/*/*.jsonl`), your Claude Code
  settings files (to see which token savers are installed), caveman's installed skill file and
  config (only when caveman is installed), and this plugin's own `prices.json` (plus refreshed prices, if you asked for them).
- **Stores:** a small settings file and one small JSON file per session in
  `~/.tokenops/claude-code` (`$TOKENOPS_DATA` if set): your saver settings, what the savers did and,
  for a saver set to `ab`, whether the session had it on.
- **Sends:** nothing by itself. What you review and send with `/tokenops:send-diagnostics send` goes to
  our form; it holds no prompts or code. The only other request is the price refresh, and only when
  you ask for it (`/tokenops:prices refresh` or `auto on`): one GET of LiteLLM's public price file
  from GitHub, with nothing of yours in it.
- **Changes:** with Saver mode on, it can hold one message after a break (you send it again to
  go on), rewrite a shell command to its RTK form, and shorten a very large tool result before
  Claude reads it. With Saver mode off, it only reads.

## Development

```
python scripts/sync-agent-plugins.py   # after changing DEFAULT_RATES or integrations/core
python -m pytest tests/claude_code
```

## Unused skills

Claude Code sends the description of every skill it lists with every call. The `skills` saver lists
the ones you never use by name only: `"name-only"` in `skillOverrides`, a documented setting in
`~/.claude/settings.json`. It is off by default; in saver mode, turn it on with
`/tokenops:saver set skills on`.

- Unused means not run by you or Claude in 30 days in any project on this machine, and listed for at
  least 14. A project's own skills keep their descriptions: one you rarely open looks unused.
- A skill listed by name only still works, for you and for Claude. Claude may pick it less often on
  its own, because it sees only the name. Once it is used, it gets its description back.
- It acts at a session's start, tells you, and takes effect from the next session. It never changes a
  `skillOverrides` entry of yours.
- `/tokenops:saver skills` shows what it did and would do, changing nothing.
  `/tokenops:saver skills restore <name>` (or `all`) undoes it and leaves the skill alone for 14 days.
- The setting does not reach skills of marketplace plugins. The dry run lists those, so you can turn
  off what you don't need in `/plugin`.

## Keep-warm

The `keepwarm` saver keeps a session's 1-hour prompt cache alive while you are away. It is off by
default; in saver mode, turn it on with `/tokenops:saver set keepwarm on`. While it is off, a new
session mentions it at most once in 14 days.

- It sends as many pings as would have paid off over your own breaks of the last 30 days.
- A background `Stop` hook wakes Claude Code, which sends one short turn. Each ping adds a few
  lines to the conversation and uses plan usage or API credit.
- The session must stay open and the machine awake. Headless (`claude -p`) sessions are skipped.
- With no internet it waits for a connection, and a ping that fails is retried up to 3 times, as long
  as the cache still lives. Only a ping that got its reply counts. To know whether it is online, it
  opens a connection to the API host Claude Code already uses and sends nothing.
- On an API key the cache lasts 5 minutes by default; keep-warm then does nothing.
