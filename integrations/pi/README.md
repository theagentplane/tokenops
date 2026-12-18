# TokenOps for Pi

**Why am I hitting my limit?** One command names the prompts that cost you the most, says why,
and what to change. Read from your own Pi session files, on your machine, and answered without a
model call. Same engine as [TokenOps for Claude Code](../claude-code/README.md).

## Install

```
git clone https://github.com/theagentplane/tokenops
pi install ./tokenops/integrations/pi
```

Pi installs a git package from the root of a repository, so this one installs from a clone; keep
the folder, Pi loads the extension from it. Run these in a terminal (PowerShell is fine), then
restart Pi. To update, `git -C tokenops pull` and restart. Then, in Pi:

| Command | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

The report is shown as a session entry that Pi does not send to the model. Needs Python 3.9+ on
PATH (`py -3` on Windows); nothing to `pip install`. From a terminal,
`python scripts/tokenops_cli.py doctor` in this folder runs the same report.

**There is no saver mode for Pi yet:** this extension only reads.

## How it reads your usage

Pi writes each session to `~/.pi/agent/sessions/<project>/<time>_<id>.jsonl`
(`$PI_CODING_AGENT_DIR`, or `$PI_CODING_AGENT_SESSION_DIR`, if set). Each assistant message is one
model call with `usage` {input, output, cacheRead, cacheWrite}. Branches you left were paid for
too, so they count; entries a forked session copied from its parent count once.

Pi runs any provider. Models in TokenOps' price book (Claude, GPT, Gemini) are priced at their list
prices; others, local models among them, are priced as Claude Sonnet 5.5, so read the dollars as
where your usage goes, not as a bill.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only, from `index.js`.
- **Reads:** your Pi session files, and Pi's `settings.json` and extension names to see whether RTK
  or caveman is already set up.
- **Stores:** refreshed prices and reminders in `~/.tokenops/pi` (`$TOKENOPS_DATA` if set).
- **Sends:** nothing, except a price refresh you ask for (one GET of LiteLLM's public price file).

## Development

The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/pi`.
