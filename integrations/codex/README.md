# TokenOps for Codex

**Why am I hitting my Codex limit?** One skill names the prompts that cost you the most, says why,
and what to change. Read from your own Codex session logs, on your machine. Same engine as
[TokenOps for Claude Code](../claude-code/README.md).

```
$tokenops:doctor

  Why am I hitting my limit?   (last 7 days, 9 sessions, 41 prompts, $3.20 at API list prices)

  Your 3 most expensive prompts  (48% of usage)

  #1  Thu 00:12  shop-api  "The test in test_calc.py fails. Run i..."
      ##########.......... 49% of that 5-hour window  |  6x your typical prompt
      CACHE EXPIRED  away 1h 10m, past the ~10m cache: one call re-sent your
                     whole 120k-token conversation uncached, at 10x the cached price
  ...
```

## Install

```
codex plugin marketplace add theagentplane/tokenops
codex plugin add tokenops@tokenops
```

Run these in a terminal, not inside a Codex session: Codex's sandbox cannot reach your Codex home
folder. On Windows, if PowerShell refuses to run `codex.ps1`, type `codex.cmd` instead of `codex`.
To update, `codex plugin marketplace upgrade tokenops`. Restart Codex after either; then, in Codex:

| Skill | What it does |
|---|---|
| `$tokenops:doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `$tokenops:doctor --card` | Also write a small picture of the summary, to share |
| `$tokenops:saver on\|off\|status` | Saver mode (below) |
| `$tokenops:prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

Codex plugins ship skills, not slash commands, so the commands are skills (`$name`). Needs Python
3.9+; nothing to `pip install`. From a terminal, `python scripts/tokenops_cli.py doctor` in this
folder runs the same report.

**Windows:** Codex's sandbox cannot start the Microsoft Store `python` alias. Approve running the
skill's command outside the sandbox when Codex asks, or install Python from python.org.

## Saver mode

`$tokenops:saver on` turns on the hooks. Off by default; every hook fails open.

- **Resume guard.** OpenAI caches your conversation automatically for a few minutes. After a
  longer break, the next message sends the whole conversation uncached, at about 10x the cached
  price. The guard holds that message once, says what it will cost, and suggests `/compact` or
  `/new` with a short note. Sending it again goes through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one.
- **Spend cap.** `$tokenops:saver cap 5 day` (or `session`) holds your next message once this session's or
  today's spend reaches $5, at API list prices. Sending it again goes through; `$tokenops:saver cap off`
  removes it.
- **Output trim.** A command's output over about 8,000 tokens is cut to its start and end, with a
  note on how to read the rest. `$tokenops:saver trim 4000` sets the size (2,500 tokens or more),
  `$tokenops:saver trim off` turns it off.
- **Loop guard.** When Codex repeats a call that keeps returning the same thing it is told so, then
  its turn is stopped.
- **Measured, not guessed.** Smart RTK is on in a random half of your sessions; after 10 on and 10
  off the saver keeps it only if it saves.

**Codex asks you to trust plugin hooks.** Installing the plugin does not run its hooks: open
`/hooks` in Codex and trust TokenOps' four hooks once. Codex asks again when an update changes
them. Plugins with hooks are not listed in the public Codex plugin directory, which is why the
install uses this repository's marketplace.

## How it reads your usage

Codex writes each session to `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (`$CODEX_HOME` if
set). Each model response is a `token_usage_record` line; older Codex versions only write
`token_count` events, which the reader uses instead. OpenAI counts cached tokens inside the input
count and reasoning inside the output count; TokenOps separates cached input and prices it at the
cache-read rate. A response copied into a forked session is counted once.

- **First message after a break:** 20,000+ uncached input tokens, at least half the conversation,
  more than 10 minutes after the previous call.
- Prices come from TokenOps' price book (`src/tokenops/framework/pricing.py`), dated; see
  `$tokenops:prices`.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only, and `rtk rewrite` when
  saver mode is on and RTK is installed.
- **Reads:** your Codex session logs, and `~/.codex/hooks.json`, `config.toml` and `AGENTS.md` to
  see whether RTK or caveman is already set up.
- **Stores:** saver settings and per-session A/B choices in the plugin's data folder
  (`$PLUGIN_DATA`, else `~/.tokenops/codex`).
- **Sends:** nothing, except a price refresh you ask for (one GET of LiteLLM's public price file).

## Development

The `tokenops_core` folder here is generated from `integrations/core`: edit the core, then run
`python scripts/sync-agent-plugins.py`. Tests: `python -m pytest tests/codex`.
