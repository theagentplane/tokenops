# TokenOps for Codex

**Why am I hitting my Codex limit?** One skill names the prompts that cost you the most, says why,
and what to change. Read from your own Codex session logs, on your machine.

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

| Skill | What it does |
|---|---|
| `$tokenops:doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `$tokenops:doctor --card` | Also write a small picture of the summary, to share |
| `$tokenops:prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

Needs Python 3.9 or later; nothing to `pip install`. On Windows, install Python from python.org if
Codex says Python is missing: its sandbox cannot start the Microsoft Store `python` alias.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only.
- **Reads:** your Codex session logs (`~/.codex/sessions`, or `$CODEX_HOME`), and `~/.codex/hooks.json`,
  `config.toml` and `AGENTS.md` to see which tools and MCP servers are set up.
- **Stores:** refreshed prices and price settings in `~/.tokenops/codex` (`$TOKENOPS_DATA` if set),
  and the picture you ask for with `--card`. Codex asks before it writes outside its sandbox.
- **Sends:** nothing of yours. The only request is the price refresh, when you ask for it: one GET of
  LiteLLM's public price file from GitHub.

Dollars are API list prices; on a ChatGPT plan they are usage against your limit.

Source, issues and the full documentation: <https://github.com/theagentplane/tokenops>
