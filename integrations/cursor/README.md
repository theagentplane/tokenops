# TokenOps for Cursor

**Why am I hitting my Cursor limit?** One skill names the prompts that cost you the most, says why,
and what to change. Same engine as [TokenOps for Claude Code](../claude-code/README.md). Cursor is
also sold as Grok Build; this plugin works in both, since its folders and hooks are the same.

```
/tokenops-doctor

  Why am I hitting my limit?   (last 7 days, 4 sessions, 31 prompts, $6.80 at API list prices)

  Your 3 most expensive prompts  (61% of usage)

  #1  Fri 01:37  shop-api  "Run the tests and fix the failing one..."
      ███████░░░░░░░░░░░░░ 33% of that day  |  5x your typical prompt
      CACHE EXPIRED  away 52m, past the ~5m cache: one call re-sent your
                     whole 140k-token conversation uncached, at 10x the cached price
  ...
```

**Usage from the day you install it.** Cursor keeps no token counts in its logs. The plugin's hooks
record each turn's tokens (Cursor gives them to the `afterAgentResponse` and `stop` hooks) in
`~/.tokenops/cursor/turns.jsonl`, and the doctor reads that file. It counts the main agent only:
Cursor does not report subagents' or reasoning tokens to hooks, and `cursor-agent -p` reports none.
So that it can name your prompts and projects, the file also keeps the first 300 characters of each
prompt you send and the path of the project folder. Nothing leaves your machine.

## Install

```
git clone -b stable https://github.com/theagentplane/tokenops
```

then copy the plugin into Cursor's local plugin folder:

- macOS and Linux: `cp -R tokenops/integrations/cursor ~/.cursor/plugins/local/tokenops`
- Windows (PowerShell): `Copy-Item -Recurse tokenops\integrations\cursor $HOME\.cursor\plugins\local\tokenops`

Then add TokenOps' hooks to your own `~/.cursor/hooks.json`:

- macOS and Linux: `~/.cursor/plugins/local/tokenops/bin/tokenops hooks install`
- Windows (PowerShell): `& "$HOME\.cursor\plugins\local\tokenops\bin\tokenops.cmd" hooks install`

Cursor's new app (the Agents window) loads a plugin's skills but never runs its hooks, only the ones
in that file. Without this step nothing is recorded there, and no saver or spend cap acts. Your own
hooks in the file are kept, and the classic editor, which runs both, still counts each turn once.
`/tokenops-saver on` adds the hooks too, and the doctor and `/tokenops-saver status` warn when they are missing or
did not run. Before you delete the plugin, run the same command with `hooks remove`.

Restart Cursor (or run **Developer: Reload Window**) and check that TokenOps is listed under
**Customize**. To update, pull and copy again. Needs Python 3.9+; nothing to `pip install`. On Windows,
hooks and skills start Python through `bin\tokenops.cmd`, which finds a real `python.exe` and skips the
Microsoft Store alias.

| Skill | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-saver on\|off\|status` | Saver mode (below) |
| `/tokenops-saver-eval` | What each saver saved or cost you |
| `/tokenops-send-diagnostics` | Review, then send, why a saver cost you more |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

Cursor plugins ship skills, not commands, so the agent runs the report with one shell command and
shows it (one short model turn). From a terminal, `bin/tokenops doctor` in this folder (or
`bin\tokenops.cmd doctor` on Windows) prints the same report.

Dollars are API list prices for the model each turn used. Cursor bills its own rates against your
plan, so read them as where usage goes. Composer and Grok models, fast mode included, use the rates on
Grok Build's models page. Models TokenOps has no price for are priced as Claude Sonnet 5.5 and flagged.

## Saver mode

New to savers? The [savers guide](../../docs/savers.md) explains each one, with the commands for every agent.

`/tokenops-saver on` turns on the hooks' saver features. Off by default; every hook fails open and
always exits 0.

- **Resume guard.** When you come back after the prompt cache expired, your first message is held
  once with what sending it will re-buy; send it again to go on, or start a new chat.
- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, the agent's shell commands are
  rewritten to their compact RTK form, except file reads, diffs and the test run after a failing one.
  In PowerShell only plain calls of programs such as `git` or `npm` are rewritten, never cmdlets. The
  rewrite only changes the command: your own allow and deny rules still decide whether it runs.
- **Spend caps.** `/tokenops-saver cap 5 day` holds your messages once today's spend reaches $5, until you
  go on with `/tokenops-saver cap +5` ($5 more from now) or `cap off`. Cursor reports tokens only when a
  turn ends, so a cap acts between messages and cannot stop a run that is under way. Also `cap 20 week`,
  `cap 10 8h` (the next 8 hours), `project` and `model <name>`; you can set several.
- **Tool policies** (the same ones the TokenOps SDK runs): an MCP tool result over about 8,000 tokens is
  trimmed to its start and end. Cursor lets a hook replace only MCP results, so for its own tools
  (Shell, Read, Grep) the agent gets a note to read a narrower part next time. An agent that repeats a
  call that keeps returning the same thing is told so.

Savers here: `resume_guard`, `rtk`, `trim`, `loop_guard`, `cap`, `prune`. `/tokenops-saver status`
lists them, and `/tokenops-saver set <saver> on|off|ab` changes one. The settings file is
`~/.tokenops/cursor/config.json`.
