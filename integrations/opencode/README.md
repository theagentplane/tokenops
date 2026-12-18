# TokenOps for opencode

**Why am I hitting my limit?** One command names the prompts that cost you the most, says why,
and what to change. Read from opencode's own session database, on your machine, and answered
without a model call, so it costs nothing. Same engine as
[TokenOps for Claude Code](../claude-code/README.md).

```
/tokenops-doctor

  Why am I hitting my limit?   (last 7 days, 8 sessions, 8 prompts, $0.10 at API list prices)

  Your 3 most expensive prompts  (72% of usage)

  #1  Fri 01:08  shop-api  "Run the tests and fix the failing one..."
      █████████░░░░░░░░░░░ 43% of that day  |  4x your typical prompt
      BIG NEW INPUT  10k new tokens entered the context
  ...
```

## Install

```
git clone https://github.com/theagentplane/tokenops
opencode plugin "$PWD/tokenops/integrations/opencode" -g
```

Run these in a terminal (PowerShell is fine). Keep `$PWD`: opencode stores the path as you give it,
and a relative one does not load from its config folder. `opencode plugin ... -g` adds the folder to your
global `~/.config/opencode/opencode.jsonc`; restart opencode. To update, `git -C tokenops pull`
and restart. Then, in opencode:

| Command | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-saver on\|off\|status` | Saver mode (below) |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

The plugin answers the commands itself: the report appears in the conversation in about three
seconds, and the model call that opencode would start after it is stopped before it is sent, so
it shows as "aborted". Needs Python 3.9+ on PATH (`py -3` on Windows); nothing to
`pip install`. From a terminal, `python scripts/tokenops_cli.py doctor` in this folder runs the
same report.

## Saver mode

`/tokenops-saver on` turns on the hooks' saver features. Off by default; every hook fails open,
and with saver mode off the plugin starts no Python at all.

- **Resume guard.** After a break longer than the prompt cache lasts, the next message re-sends
  the whole conversation at the full input price. The guard holds that message once, says what
  it will cost, and suggests `/compact` or `/new` with a short note. Sending it again goes
  through.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one. On
  Windows opencode's shell is PowerShell, so only plain calls of programs such as `git` or
  `npm` are rewritten, never cmdlets.
- **Tool policies** (the same ones the TokenOps SDK runs): a tool result over about 8,000 tokens
  is trimmed to its start and end with a note on how to read the rest (`/tokenops-saver trim 4000`
  sets the size, 2,500 or more), and an agent that repeats
  a call that keeps returning the same thing is told so, then stopped.
- **Spend cap.** `/tokenops-saver cap 5 day` (or `session`) holds your next message once this
  session's or today's spend reaches $5, at API list prices.
- **Measured, not guessed.** Smart RTK is on in a random half of your sessions; after 10 on and 10
  off the saver keeps it only if it saves.

## How it reads your usage

opencode 1.2 and later keep every session in SQLite: `~/.local/share/opencode/opencode.db`
(`$XDG_DATA_HOME/opencode`, or `$OPENCODE_DB`). TokenOps opens it read-only. Each assistant
message is one model call with `tokens` {input, output, reasoning, cache: {read, write}};
`input` excludes cached tokens and reasoning is billed as output. Subagent sessions
(`parent_id` set) count toward cost but not as your prompts.

opencode runs any provider. Models in TokenOps' price book (Claude, GPT, Gemini) are priced at
their list prices; others, opencode's free models among them, are priced as Claude Sonnet 5.5 so
the report still shows where usage goes.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only, from `index.js`; and
  `rtk rewrite` when saver mode is on and RTK is installed.
- **Reads:** opencode's session database, and `~/.config/opencode` to see whether RTK or caveman
  is already set up there.
- **Stores:** saver settings and per-session A/B choices in `~/.tokenops/opencode`
  (`$TOKENOPS_DATA` if set). `TOKENOPS_DEBUG=1` logs the plugin's steps to
  `~/.tokenops/opencode-plugin.log`.
- **Sends:** nothing, except a price refresh you ask for (one GET of LiteLLM's public price file).

## Development

The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/opencode`.
