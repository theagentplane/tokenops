# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.16.1] - 2026-12-30

Compatible: one fix, for Codex on a ChatGPT plan; the SDK and the other agents behave as before. Update
your plugin to get it; its README says how. Plugin versions: Claude Code 0.13.1; Codex, Gemini CLI and
Antigravity 0.9.1; opencode, Copilot CLI and Pi 0.8.1; Qwen Code 0.7.1; Cursor 0.4.1.

### Fixed

- Cursor: usage tracking, savers and spend caps work in Cursor's new app (the Agents window). It runs the
  hooks in `~/.cursor/hooks.json` but not a plugin's, so TokenOps recorded nothing there and said nothing.
  `/tokenops-saver on`, or `tokenops hooks install`, now adds TokenOps to that file and keeps your own hooks
  (ADR 0032). The doctor and `/tokenops-saver status` warn when the hooks are missing or did not run.
- Codex resume guard: on a ChatGPT plan it holds a message after 2 hours idle instead of 30 minutes,
  because the cache often lasts longer than 30 minutes, and says the cache has "probably" expired. It now
  suggests `/new` first: once the cache is gone, `/compact` reads the whole conversation uncached too.

## [2.16.0] - 2026-12-29

Compatible: the SDK is unchanged. In the agent plugins, spend caps now stop a run, and a cap you already
set keeps its amount and time frame but now holds until you go on (see Changed). Update your plugin to get
it; its README says how. Plugin versions: Claude Code 0.13.0; Codex, Gemini CLI and Antigravity 0.9.0;
opencode, Copilot CLI and Pi 0.8.0; Qwen Code 0.7.0; Cursor 0.4.0.

### Added

- Saver, spend caps that stop a run (ADR 0031): once a cap is reached, every tool call is refused and the
  agent is asked for a short summary, in every agent but Cursor. `saver cap +5` goes on for $5 more.
  - Over a session, a day, a week or the next hours (`cap 10 8h`), from now (`cap 10 session now`), on one
    project (`cap 20 week project`) or one model (`cap 5 day model opus`). Several apply at once.
  - Copilot CLI gets a spend cap for the first time.
  - Subagents count in Codex, Gemini CLI, Qwen Code and opencode, as they did in Claude Code.
- A [savers guide](docs/savers.md): what each saver does, and the commands to use it in each agent.

### Changed

- Saver, spend cap: messages are held until you type `saver cap +<dollars>` or `saver cap off`. Before,
  sending the same message again went through. A cap you already set keeps its amount and time frame.
- Claude Code keep-warm sends no ping once a spend cap is reached.

### Fixed

- Gemini CLI: the extension was switched off after its first run by Gemini CLI's integrity check (seen on
  0.74.1), because Python wrote compiled files into its folder. They now go to TokenOps' data folder. If
  it is off, uninstall and install it again.

## [2.15.1] - 2026-12-28

Compatible: a bug fix in the agent plugins; the SDK is unchanged. Update your plugin to get it; its
README says how. Plugin versions: Claude Code 0.12.1; Codex 0.8.5; Gemini CLI and Antigravity 0.8.4;
opencode, Copilot CLI and Pi 0.7.4; Qwen Code 0.6.4; Cursor 0.3.4.

### Fixed

- Saver, daily spend cap: a session that began before midnight no longer has yesterday's spend counted
  as today's, which held a message too early with a wrong "you have spent $X today". Affects every
  plugin with a spend cap.

## [2.15.0] - 2026-12-28

Compatible: additive. The new `skills` saver is in the Claude Code plugin and is off by default. The SDK
gains prices for Opus 5.6 and Sonnet 5.6 and is otherwise unchanged. Update your plugin to get the rest;
its README says how. Plugin versions: Claude Code 0.12.0; Codex 0.8.4; Gemini CLI and Antigravity 0.8.3;
opencode, Copilot CLI and Pi 0.7.3; Qwen Code 0.6.3; Cursor 0.3.3.

### Added

- Claude Code plugin: a `skills` saver, off by default. Claude Code sends every skill's description
  with every call; the saver lists the ones you have not used in 30 days by name only, through the
  documented `skillOverrides` setting. They still work, and one you use gets its description back
  (ADR 0030). Turn it on with `/tokenops:saver set skills on`; `/tokenops:saver skills` is a dry run.
- Prices for Claude Opus 5.6 and Sonnet 5.6.

### Fixed

- Claude Code keep-warm: with no internet, a ping now waits for a connection while the cache still
  lives, and a ping that fails is retried up to 3 times. Only a ping that got its reply counts toward
  the limit and the reported spend, and `saver status` says why it stopped.
- Claude Code keep-warm: a prompt that quotes the ping's text is a real prompt again, and a background
  task's notification no longer counts as one.
- A model newer than the price book no longer takes an older version's price as if it were known.
  Opus 5.6 was priced as Opus 5, so its dollar figures were 25% too high on input and output, and 2.5
  times too high on cache reads.

## [2.14.0] - 2026-12-24

Compatible: additive. The new saver is in the Claude Code plugin and is off by default; the SDK is
unchanged. Update your plugin to get it; its README says how. Plugin versions: Claude Code 0.11.0;
Codex 0.8.3; Gemini CLI and Antigravity 0.8.2; opencode, Copilot CLI and Pi 0.7.2; Qwen Code 0.6.2;
Cursor 0.3.2.

### Added

- Claude Code plugin: a `keepwarm` saver, off by default. A background `Stop` hook keeps the
  1-hour prompt cache alive while you are away (ADR 0029). In saver mode, turn it on with
  `/tokenops:saver set keepwarm on`; while it is off, a session start mentions it at most once in
  14 days.
- `scripts/build-listing-bundles.py` packs the Claude Code, Gemini CLI and Codex plugins the way their
  official catalogs accept them. It publishes nothing.

### Changed

- The other agents list `keepwarm` among the savers and say that only the Claude Code plugin can run it.
- The Codex plugin icon is now 512x512, so awesome-codex-plugins accepts it.

## [2.13.2] - 2026-12-21

Compatible: patch. Only the Codex plugin changed (0.8.2); the SDK and the other plugins are unchanged.
Update your Codex plugin to get it; its README says how.

### Changed

- The Codex plugin folder now has its own LICENSE, SECURITY.md and `.codexignore`, so catalogs that copy
  only that folder (such as awesome-codex-plugins) carry the license and the security policy with it.
  The HOL plugin scanner scores it 96/100.
- `.env.example` no longer holds a placeholder OpenAI key; the value is empty until you paste yours.

## [2.13.1] - 2026-12-21

Compatible: patch. Every change is in the coding-agent plugins; the SDK is unchanged. Update your plugin
to get these changes; its README says how. Plugin versions: Claude Code 0.10.1; Codex, Gemini CLI and
Antigravity 0.8.1; opencode, Copilot CLI and Pi 0.7.1; Qwen Code 0.6.1; Cursor 0.3.1.

### Fixed

- The Copilot CLI plugin now follows the Agent Plugins v1.0.0 layout, so GitHub's awesome-copilot
  catalog can list it: `plugin.json` declares its `$schema` and no longer has the `skills` and `hooks`
  fields, and the hooks moved to `com.github.copilot/hooks/hooks.json`. Copilot CLI and VS Code find
  `skills/` and that hooks file by location, so the skills and hooks work as before.
- Copilot: a pause is judged against the cache lifetime Copilot logs for each call (`cacheExpiresAt`, or
  the checkpoint's `modelCacheState`), 30 minutes in current logs, not a 5-minute guess. A 10-minute
  pause is no longer called a cache break. The resume guard waits for the same lifetime.
- Every agent: where the log does not give the cache lifetime, the doctor and the resume guard use the
  provider's documented default for the model before the agent's fixed one: 5 minutes for Claude,
  30 minutes for GPT-5.6 and later, 10 minutes for older OpenAI models. Codex on GPT-5.6 and later
  moves from 10 to 30 minutes.

## [2.13.0] - 2026-12-21

Compatible: additive. Every change is in the coding-agent plugins; the SDK is unchanged. Update your
plugin to get these changes; its README says how. Plugin versions: Claude Code 0.10.0; Codex, Gemini CLI
and Antigravity 0.8.0; opencode, Copilot CLI and Pi 0.7.0; Qwen Code 0.6.0; Cursor 0.3.0.

### Added

- The doctor says what every call starts with, and what in it you never use (ADR 0027). In Claude Code
  the fixed-overhead finding now splits the start into its parts (system prompt, skill list, MCP tool
  names and instructions, subagent list, and the rest), and two new findings name the MCP servers and the
  skills that loaded in your sessions but were never used, with their tokens per call, what they cost
  and how to turn them off. Codex, Gemini CLI, Copilot CLI, Cursor and opencode read their MCP config and
  name the servers set up there that no session called. Cursor's ledger now marks MCP tool calls.
- A new saver, `mcp`, switches off the MCP servers you never call or that never start (ADR 0028). It is
  off until you run `saver set mcp on`. At a session's start it then switches off every server set up
  for 7 days and not called in them (`"mcp": {"unused_days": 14}` in `config.json` changes that), and in
  Claude Code every server whose last 10 starts failed, with the reason. The first time in a project it
  names each server, why, and how to undo it; after that, one line each. It takes effect from the next
  session. `saver mcp` shows what it did and would do, changing nothing. `saver mcp restore <name>|all`
  turns a server back on; TokenOps then leaves it alone for 14 days, also when you turn it back on in the
  agent itself. It only uses settings and commands the agents document: this project's settings in Gemini
  CLI, Qwen Code and opencode, every project's in Claude Code, Codex, Copilot CLI and Antigravity. Cursor
  gets a report only. In Gemini CLI, which sends every tool definition with every call, it also cuts a
  server you use to the tools you called. The doctor counts calls per MCP tool, names servers that never
  start, and points at the saver. Qwen Code and Antigravity now get the "set up but never called" finding too.

## [2.12.0] - 2026-12-21

Compatible: additive, plus fixes. Every change is in the coding-agent plugins and the release process;
the SDK is unchanged. Update your plugin to get these changes; its README says how. Plugin versions:
Claude Code 0.9.0; Codex, Gemini CLI and Antigravity 0.7.0; opencode, Copilot CLI and Pi 0.6.0; Qwen
Code 0.5.0; Cursor 0.2.0.

### Added

- The doctor report, in every agent, now starts with the answer: a headline, three key figures (usage,
  biggest cause, most expensive prompt) and the change to make first; the other changes, prompts, sessions
  and where usage goes follow (ADR 0026). In a terminal it is coloured, with an ASCII fallback; in Claude
  Code, Codex, Copilot, Cursor and opencode the agent shows it as Markdown (tables, links) instead of a
  code block. The Antigravity App and IDE get the same Markdown, which the model never reads; its CLI
  gets the terminal layout. `doctor --format auto|ansi|text|plain|markdown` picks one; `--color` still
  works.
- Every report ends with a "Report an issue" link to a new doctor issue form, filled in with only your
  agent, plugin version and OS. A second link joins the Slack feedback group.

### Changed

- Plugin installs now follow the `stable` branch, which moves only on a release: Claude Code and Copilot
  add the marketplace as `theagentplane/tokenops#stable`, Codex with `--ref stable`, clone installs use
  `git clone -b stable`, and Antigravity installs from `tree/stable`. Codex no longer re-pulls the plugin
  from `main` on every merge, which dropped your hook approval each time. Installed before? Codex: remove
  the marketplace and add it again; clones: `git -C tokenops switch stable` once.
- Every release bumps the version of each plugin that changed, and a new check fails the release
  otherwise, so `claude plugin update` and the other agents' updates always see the new version.

### Fixed

- Codex: the doctor report no longer shows `###`, `####` and `<br>` in the Codex CLI. In Codex only, its
  headings are bold lines and ` · ` separates a key figure from its note; other agents are unchanged.
- Codex: a large output no longer stops a script halfway. Codex often runs commands from a small script,
  and there the output trim made the script fail, so its later commands never ran. TokenOps now leaves
  such an output whole, tells Codex to read less next time and counts no saving. The loop guard's stop,
  which Codex ignores in a script, is now a note to stop and ask you. Other commands are handled as before.
- Codex: `$tokenops:saver` and the doctor still warn that Codex skipped the TokenOps hooks after you change
  a saver setting, or turn saver mode off and on, in that chat. They went by the last settings save, so any
  change hid the warning. They now go by when saver mode was first turned on, kept as `saver_on_at`.
- Copilot: the doctor's sessions table now shows each session's own id. Every Copilot log is named
  `events.jsonl`, so every row read "events" and `--session` could not pick one.

## [2.11.0] - 2026-12-19

Compatible: additive, plus fixes. Almost every change is in the coding-agent plugins; the SDK's only change
is the new Grok and Composer rows in its price table. Update your plugin to get these changes; its README says how.

### Added

- The doctor, in every agent, now looks across calls as well as at single prompts (ADR 0023): your most
  expensive sessions and `doctor --session last|ID` for one of them; the fixed overhead of system
  prompt, tools and memory files re-sent on every call; many small steps on a big context; compaction
  that still leaves a large context; and whether a 1-hour cache costs more than it saves for you.
  In Claude Code it also counts calls per tool and files read again unchanged, and names turns that
  another program started, such as `(automated: wake)`, instead of folding them into one prompt.
- TokenOps for Cursor (also sold as Grok Build), `integrations/cursor`: `/tokenops-doctor`, saver mode
  (resume guard, smart RTK, spend cap, loop guard, and the output trim for MCP tools) and the other
  skills, on the shared core. Cursor's logs hold no token counts, so its hooks record each turn's tokens
  in a local ledger and the doctor reads that: usage from the day you install it, parent agent only
  (ADR 0024). Plugin version 0.1.0.
- Prices for Grok Build's own models: Composer 2 and 2.5, and Grok 4.3 to 4.7, with Cursor's fast-mode
  and Grok 4.7 500K rates as their own rows. The Cursor doctor no longer prices them as Claude Sonnet 5.5,
  and it prices their cache writes as plain input, since neither xAI nor Cursor charges extra for them.
- `prices refresh` now takes xAI's Grok rows from LiteLLM's list too (LiteLLM reads them from xAI's own
  API), so Grok 4.3 to 4.7 stay current. `prices status` and `prices refresh` name the shipped rows the
  list does not have (Composer, Cursor's fast and 500K modes, a few others), which keep the plugin's date.

### Changed

- The Copilot doctor shows the AI credits Copilot recorded for each call (one is $0.01) instead of API
  list prices, and prices models it had no price for (such as MAI Code 2 Flash, VS Code's automatic
  pick) at the rates Copilot billed, instead of as Claude Sonnet 5.5 (ADR 0025). On a test machine's
  logs the report went from $0.37 to 2.1 AI credits ($0.02). Calls with no credits recorded keep list
  prices, and the report says how many.
- Antigravity plugin 0.6.0 works in the Antigravity App and IDE, not only the `agy` CLI (tested live on
  Windows with App 2.42 and IDE 2.10). The doctor now also reads `~/.gemini/antigravity`, where the App
  and IDE keep their chats, and names their workspace from `conversation_summaries.db`. The App and IDE
  send a skill picked from the menu as `/doctor`; the hook now answers it when the message points at
  TokenOps' own skill file, or when no other plugin has a skill of that name. An Antigravity session
  is named by its conversation, not by the shared `transcript_full` file name, so `doctor --session ID`
  finds it.
- The doctor suggests a 1-hour cache only when your pauses of 5 to 60 minutes cost more than the
  longer cache would add, and suggests 5 minutes when the 1-hour premium is the larger one.
- The Copilot CLI plugin also covers Copilot Chat in VS Code: VS Code's Copilot agent loads the plugin and
  writes the same session logs. The README says what differs there.
- Versions: Claude Code 0.8.0; Codex, Gemini CLI and Antigravity 0.6.0; opencode, Copilot CLI and Pi 0.5.0;
  Qwen Code 0.4.0; Cursor 0.1.0 (new). Every plugin changed, so every version moves, and
  `claude plugin update` now picks up the fixes below.

### Fixed

- The resume guard, in every agent, no longer holds a message no person typed, which nobody
  would send again, so its work never started: a brief or relay another program sent (also over
  Remote Control), a background task reporting back, a cloud session, or a headless (`-p`) or Agent
  SDK run. Set `TOKENOPS_AUTOMATED=1` for a scheduler or CI job the guard cannot tell apart.
- Claude Code: the output trim no longer counts a saving on a Bash result that Claude Code saved to a
  file. Past its inline limit (30,000 characters, or `bashOutputMaxChars`), Claude Code shows the model
  only a short preview, so TokenOps now leaves that result alone and records nothing.
- Codex: `$tokenops:saver` and the doctor warn when Codex skipped the TokenOps hooks in your last session.
  Codex runs plugin hooks only once you trust them, asks again after every plugin update, and still
  logs the skipped hooks as run, so saver mode said "on" while nothing ran (seen in the Codex VS Code
  extension on Windows). The warning says where to trust them (Settings > Hooks in VS Code and the Codex
  app, `/hooks` in the terminal) and to start a new chat.
- Codex: `$tokenops:saver on` works on Windows. The skills now call the CLI by its full path (retried
  outside the sandbox, the relative `..\..\bin\tokenops.cmd` was not found), and the skills that save
  settings ask to run outside the sandbox on the first try. Every plugin's CLI prints one line instead of
  a traceback when it cannot write its settings.
- Codex: saver mode no longer rewrites commands to RTK on Windows, for now. Codex's sandbox runs commands
  as a separate user (`CodexSandboxOffline`), where RTK 1.2.0 stops with "Cannot determine Claude config
  directory", even with `HOME` set, so `git log` and others failed. `$tokenops:saver status` says why.
- On Python 3.10, the plugins no longer skip log entries whose timestamp has a fraction that is not exactly
  3 or 6 digits long. In Claude Code this now also covers the doctor's prompt list and the resume guard,
  which parsed timestamps on their own (the guard stayed silent on such a timestamp).
- The doctor names a project from a Windows path on any OS (it showed the whole path on macOS and Linux).
- Hooks read a payload that starts with a UTF-8 byte-order mark (Windows PowerShell 5.1 adds one when it
  pipes text); before, every hook silently did nothing on such input.
- The doctor calls a prompt a LONG LOOP only when it led to 5 or more model calls; before, one or two
  calls that mostly re-read the conversation got that label.

## [2.10.0] - 2026-12-18

Compatible, with one changed default (see Changed). Every change is in the coding-agent plugins (ADR 0021,
ADR 0022); the SDK (`src/tokenops`) is the same as in 2.9.0.
Update your plugin to get these changes; its README says how.

### Added

- Each saver has its own setting, `on`, `off` or `ab`: `saver set <saver> on|off|ab` in the agent, or
  `savers` in the plugin's `config.json`. `saver status` lists them and says which ones an agent cannot run.
- `saver-eval` in every agent: the tokens and dollars each saver saved or added, how sure that is, and
  the command that turns off the ones that cost extra. It never changes a setting by itself.
- `send-diagnostics` in every agent, to help us find out why a saver cost you more. It sums up a window of
  1 to 30 days as ranges, shows everything that would be sent, and sends it only when you type `send`.
  Prompts, output, commands, paths and project names are never in it, and `DO_NOT_TRACK` refuses it.
  `TELEMETRY.md` lists every field.

### Changed

- Saver mode no longer tests RTK and caveman by itself or turns one off by itself. RTK is on in every
  session unless you set it to `ab` or `off`; caveman is off until you turn it on. A saver that an
  earlier version turned off stays off.
- `saver policy <name> on|off` still works for the trim, loop guard and prune, but no longer accepts
  `tool_fix`, which had no list of your agent's tools to check against.
- Versions: Claude Code 0.7.0; Codex, Gemini CLI and Antigravity 0.5.0; opencode, Copilot CLI and Pi 0.4.0;
  Qwen Code 0.3.0.
- The README documents `doctor --card` and says that its 65% less spend is from the demo.

### Fixed

- Claude Code and Codex: `saver on` had no effect in a normal install. The command saved the setting in
  `~/.tokenops`, but the hooks read the agent's own plugin data folder. Both use `~/.tokenops` now.
- The action log now records when the resume guard holds a message, so `saver status` and `saver-eval` count it.

## [2.9.0] - 2026-12-18

Compatible: additive only. Every change is in the coding-agent plugins; the SDK (`src/tokenops`) is
the same as in 2.8.0.

### Added

- Saver mode for Pi (ADR 0020): resume guard, smart RTK, output trim, loop guard and spend cap, with
  `/tokenops-saver`. Pi moves to 0.2.0.
- Every plugin README says how to update.

### Fixed

- Copilot CLI's skills run `tokenops.cmd` as a plain path on Windows. Copilot cannot match `& "path"` to
  an allow rule, so it refused the command when nobody was there to approve it. The plugin moves to 0.2.1.

## [2.8.0] - 2026-12-18

Compatible: additive only. Every change is in the coding-agent plugins (ADR 0019); the SDK (`src/tokenops`) is
the same as in 2.7.0. The Claude Code plugin moves to 0.5.0; update it if its commands stop with "Shell command
permission check failed".

### Added

- TokenOps for Qwen Code: an extension with the doctor, prices and full saver mode.
- TokenOps for Pi: an extension with `/tokenops-doctor` and `/tokenops-prices`. No saver mode yet.
- Output trim in Claude Code (shell and MCP results) and Codex, whose hooks can now replace a tool's
  output; Codex also gets the loop guard. `saver trim <tokens>` sets the size in every agent that
  has the trim: Antigravity's hooks see no tool output, so it has none.
- The doctor ends with a summary to share: what saver mode saved and your top cause.
  `doctor --card` also writes it as an SVG. Neither holds prompts, project names or paths.
  `saver status` shows the saving, which counts only tokens trimmed from tool results.
- Copilot CLI installs from a marketplace: `copilot plugin marketplace add theagentplane/tokenops`,
  then `copilot plugin install tokenops@tokenops`.
- One setup table for all eight agents in the README.
- The Codex, Gemini CLI and Antigravity plugins move to 0.3.0, opencode and Copilot CLI to 0.2.0;
  Qwen Code and Pi start at 0.1.0.

### Fixed

- Claude Code plugin: `/tokenops:doctor`, `/tokenops:saver` and `/tokenops:prices` stopped with "Shell command
  permission check failed" in Claude Code 2.1.351, which no longer runs a command line holding
  `${ARGUMENTS:-7}`. They pass the arguments on plainly now.
- opencode README: the install uses an absolute path. opencode stored a relative one as given, so the
  plugin never loaded.
- Smart RTK no longer turns itself off in opencode, Gemini CLI and Copilot CLI because a permission
  rule mentions `rtk`.
- The doctor no longer says `/compact` would have saved a negative share after a break in a small
  conversation.

## [2.7.0] - 2026-12-18

Compatible: additive only. Every change is in the coding-agent plugins; the SDK (`src/tokenops`) is the
same as in 2.6.0. The Claude Code plugin moves to 0.4.0, the Codex, Gemini CLI and Antigravity plugins to
0.2.0, and the opencode and Copilot CLI plugins start at 0.1.0.

### Added

- TokenOps for opencode and GitHub Copilot CLI (ADR 0018): the doctor, saver mode and prices commands, on the
  shared core and governor. opencode: `opencode plugin <path> -g`, commands answered with no model call, and the
  resume guard, smart RTK, tool policies and spend cap. Copilot CLI:
  `copilot plugin install theagentplane/tokenops:integrations/copilot-cli`, smart RTK and the tool policies (its
  hooks cannot hold a prompt). Compatible.
- Saver mode in the Claude Code, Codex, Gemini CLI and Antigravity plugins runs the SDK's own policies
  through one governor in the shared core (ADR 0017). Each plugin carries a generated copy of
  `tokenops.framework` (`tokenops_engine`), and each agent gets as much as its hooks allow:
  - `tool_output_cap`: a tool result over 8,000 tokens is trimmed to its start and end (Gemini CLI), or the
    model is told to read less next time (Claude Code).
  - `progress_guard`: an agent repeating a call that returns the same thing is steered, then its turn is
    stopped (Claude Code, Gemini CLI).
  - A spend cap in every agent: `saver cap <dollars> [day|session]` holds the next prompt once the session's
    or today's spend reaches it, at API list prices; sending again goes through.
  - `saver policy <name> on|off` turns a policy on or off; `tool_output_prune` (hides comments and
    docstrings in code the agent reads) is opt-in. `saver status` lists the policies, the cap and what acted.
  - Codex plugin, Gemini CLI extension and Antigravity plugin move to 0.2.0. In Claude Code and Gemini CLI a hook now runs after every tool call;
    with saver mode off it returns before starting Python.

### Fixed

- Antigravity plugin 0.1.1: the commands are `/tokenops:doctor`, `/tokenops:saver` and `/tokenops:prices`, as in
  Claude Code and Gemini CLI. agy prefixes a plugin's skills with its name, so the menu showed
  `/tokenops:tokenops-doctor`, which the hook did not answer. The old spellings still work. If a command
  says the hooks did not run right after an install, restart agy. The report now shows in agy 1.6's terminal
  screen (sent as a user message; it showed nothing before).
- Codex plugin 0.1.1: the skills are `$tokenops:doctor`, `$tokenops:saver` and `$tokenops:prices` (Codex showed
  `$tokenops:tokenops-doctor`). On Windows the skills run `bin\tokenops.cmd`, which finds a real `python.exe`:
  Codex's sandbox cannot start the Microsoft Store `python` alias, so the doctor failed after trying for
  minutes. The doctor no longer fails when its state folder is read-only (Codex's sandbox).
- Smart RTK on Windows: in agents whose shell is PowerShell (Codex, Gemini CLI, Antigravity), only plain calls of
  programs RTK knows (`git`, `npm`, `pytest`, `cargo`, ...) with no pipes, variables or other PowerShell syntax are
  rewritten. `rtk rewrite` speaks POSIX shell, so `Get-Content big.log` became `rtk Get-Content big.log`, which failed.
- Codex and Gemini CLI READMEs: run the install in a terminal, not inside the agent; `codex.cmd` on Windows
  when PowerShell blocks `codex.ps1`.

## [2.6.0] - 2026-12-17

Compatible: additive only. The `tokenops` CLI package (`uvx tokenops doctor`) and the Claude Code
plugin move to 0.3.0.

### Added

- Antigravity CLI plugin (`integrations/antigravity`, ADR 0016): `/tokenops-doctor`, `/tokenops-saver` and
  `/tokenops-prices`, answered by the plugin's hook without a model call, plus the resume guard and smart RTK.
  Install with `agy plugin install integrations/antigravity`.
- Gemini CLI extension (`integrations/gemini-cli`, ADR 0015): `/tokenops:doctor`, `/tokenops:saver` and
  `/tokenops:prices`, answered by the extension's hook without a model call, plus the resume guard and smart
  RTK. Install from a clone with `gemini extensions install tokenops/integrations/gemini-cli`.
- Codex plugin (`integrations/codex`, ADR 0014): `$tokenops-doctor`, `$tokenops-saver` and `$tokenops-prices`
  skills on Codex's own session logs, with the resume guard and smart RTK as hooks. Install with
  `codex plugin marketplace add theagentplane/tokenops`, then `codex plugin add tokenops@tokenops`.
- One doctor core for every coding-agent plugin (`integrations/core`, ADR 0013), copied into each plugin by
  `scripts/sync-agent-plugins.py`. `/tokenops:prices` shows how old the prices are and `refresh` fetches
  them; automatic refresh is opt-in (`auto on`), otherwise the doctor nudges at 7, 15, 30, 45... days.
  `tokenops doctor 30` takes the number of days as a plain argument.
- Prices for OpenAI (GPT-5.x, GPT-6.x, Codex) and Gemini (3.x, 4) models in the price book, pulled once
  from LiteLLM and checked against OpenRouter; dated by `PRICES_AS_OF`.

### Changed

- Claude Code plugin 0.1.1: adds an icon, lists "TokenOps" as the author, and no longer reads
  `ANTHROPIC_BASE_URL` to detect a proxy (raised by Anthropic's plugin directory review).

## [2.5.0] - 2026-11-26

### Added

- Claude Code plugin (`integrations/claude-code`, ADR 0009): `/tokenops:doctor` answers "Why am I hitting
  my limit?" from your local session logs: usage by cause (re-buying the cache after breaks, re-reading
  context, output, new context) and what to change, including whether caveman or RTK can help your kind of
  work. Install with `/plugin marketplace add theagentplane/tokenops`, then `/plugin install tokenops@tokenops`.
- Claude Code saver mode (ADR 0010), off until `/tokenops:saver on`. Resume guard: holds the first message
  to a session whose prompt cache has expired, once, with its cost and cheaper ways on; sending it again goes
  through.
- Claude Code saver mode: smart RTK. With RTK installed (and its own hook removed), shell commands are rewritten
  to their compact RTK form, except file reads, `git diff`/`git show` and a test run after a failing one.
- Claude Code saver mode: saver A/B. Smart RTK and caveman are each switched on in a random half of sessions;
  after 10 sessions per side, `/tokenops:doctor` shows the measured change in usage per prompt and the saver mode
  keeps a saver only when it saves.
- Weekly check of the Claude rates in the price book against Anthropic's pricing page; it opens an issue when
  they differ (`scripts/check-claude-prices.py`, `.github/workflows/claude-prices.yml`).

### Fixed

- Claude prices in the default price book are now Anthropic's current list prices, with each model's
  cache-read rate set explicitly (it defaulted to half the input rate, 5 to 20 times too high for Claude).
  Adds Claude Opus 5.5, Opus 5, Sonnet 5.5, Sonnet 5, Haiku 5.5 and the Fable models; Opus 4.8 was priced
  at 3x its list price. `CACHE_WRITE_5M` and `CACHE_WRITE_1H` give Anthropic's cache-write multipliers.
  **Upgrade note:** cost figures and budget halt points for Claude runs change (most drop; Haiku 4.5
  rises 25%), and calls to the newly listed models are priced instead of failing closed with "no price".

## [2.4.0] - 2026-11-17

### Added

- `budget_pace` (opt-in): after each model call, injects the run's spend as a percentage of
  `soft_limit_micros` with the two earlier calls (`50% used (t-1: 41%, t-2: 35%)`), and says the limit is
  soft so the model changes strategy only where it expects no loss in quality. `points` sets how many calls
  to show. It never halts.

## [2.3.0] - 2026-11-11

### Added

- `progress_guard` `input_repeats` (opt-in, default `0` = off): fires when the newest message sent to the model is
  the same text on at least that many calls in the window, even when the agent varies its actions and replies;
  `input_simhash_threshold` (default `0` = exact) allows near-duplicates
  ([#199](https://github.com/theagentplane/tokenops/issues/199)).

### Changed

- `progress_guard`: the signal reason and the injected nudge now say what stalled (tool result, model output or
  input). Detection, parameters and defaults of the existing checks are unchanged; the model-output check's text used
  to say "same action with the same result".

## [2.2.0] - 2026-11-09

### Added

- Cache affinity (opt-in): `wrap_complete(..., cache_affinity="auto")` and `wrap_stream` send one routing hint per
  agent run (`prompt_cache_key` for OpenAI and Azure, or an explicit body field or header) so the provider's prompt
  cache hits, with one fail-soft re-send if the provider refuses it. Off by default; see
  [docs/cache-affinity.md](docs/cache-affinity.md)
  ([#196](https://github.com/theagentplane/tokenops/issues/196)).

## [2.1.0] - 2026-11-08

### Added

- `tool_output_prune` (opt-in): hides comments and docstrings in source-code tool results, keeping code and the
  line count. Python by default; `languages` adds Go, Java, Rust and C/C++ (or `"auto"`), detected from the text alone
  ([#191](https://github.com/theagentplane/tokenops/issues/191)).
  Plane-managed configuration needs `agentplane-control-plane>=1.0.2`, which adds the template to its allow-list.
- `tool_output_prune` handles JavaScript/TypeScript (`js`), shell and SQL, opt-in through `languages`. New param
  `keep_jsdoc_types` (default true) keeps JSDoc blocks that carry types. Shell is left out of `"auto"`
  ([#191](https://github.com/theagentplane/tokenops/issues/191)).

## [2.0.1] - 2026-10-15

### Changed

- The end-to-end test plane no longer serializes requests: control plane 1.0.1 takes the SQLite
  write lock up front ([control-plane#28](https://github.com/theagentplane/control-plane/issues/28)),
  so concurrent Chronicle delivery and ledger writes no longer fail with `database is locked`.

## [2.0.0] - 2026-10-15

Removes what 1.1 deprecated. **No behaviour changed**; only import paths and alias names are
gone. Migration table: [docs/migration-1.x-to-2.0.md](docs/migration-1.x-to-2.0.md).

### Removed (breaking)

- **`tokenops.control`**: the package and every `tokenops.control.<module>` shim. Import from
  `tokenops`, `tokenops.framework`, `tokenops.capabilities`, `tokenops.interfaces` or
  `tokenops.repositories`. *Consumers:* rewrite `tokenops.control.<module>` to the layer that
  owns it (the 1.1 `DeprecationWarning` named the new path).
- The 1.x registration aliases: `RunRegistration`, `RunNotRegisteredError`, `bound.registration`,
  `current_registration`, `bind_registration`, `require_registration` and
  `merge_registration_dims`. *Consumers:* use `HopAttribution`, `NoGovernanceScopeError`,
  `bound.hop`, `current_hop`, `bind_hop`, `require_hop` and `merge_hop_dims`.

## [1.1.0] - 2026-10-15

The governor code is split into the layers `AGENTS.md` describes, and the layering is now
enforced. **No behaviour changed and no 1.0 import broke**: every old path keeps working as a
deprecated shim until 2.0 ([ADR 0006](docs/adr/0006-layered-packages-with-deprecated-shims.md)).

### Added

- `tokenops.framework` (in-process machinery, no network), `tokenops.capabilities`
  (`tokenops_run`, `wrap_complete`, the Chronicle hook) and `tokenops.interfaces`
  (`instrument_app`, HTTP error mapping), each with an `__all__`.
- `LedgerBackend` and `LedgerWriter` protocols (`tokenops.framework`): the ledger depends on
  these, and `ControlPlaneClient` and `LedgerEventWriter` satisfy them.
- `tests/test_layering.py` fails if a layer imports one above it.

### Changed

- `tokenops.control.<module>` is now a deprecated alias of the module's new home (the same
  module object, with a `DeprecationWarning` on import), and `import tokenops.control` warns.
  Import from `tokenops`, or from the layer packages. Removed in 2.0. Where each module went:
  `control/{attribution,boundary,config,context,core,engine,ledger,models,policies,policy_labels,
  pricing,request_context,usage}` is `framework/`; `control/{crossing,integration,ledger_writers,
  run,chronicle_trace_utils}` is `capabilities/`; `control/{http,instrument}` is `interfaces/`.
- The control-plane wire types (`LedgerEvent`, `PrecheckRequest`, `PrecheckResult`,
  `ApplyResult`, ...) are defined in `tokenops.framework.ledger_types`; `tokenops.repositories`
  still exports them.
- Files split by concept: `integration.py` into `complete_wrapper.py`, `stream_wrapper.py`,
  `step_observation.py` and `framework/message_steering.py`; `ledger.py` into `budget.py`,
  `ledger_events.py` and `ledger.py`. `capabilities/integration.py` remains as a re-export.
- `mypy --strict` flags are enforced on the four layered packages.

## [1.0.1] - 2026-10-15

### Fixed

- **Governance silently off under `chronicle.instrument_httpx()`.** TokenOps' own control-plane
  requests were recorded as crossings, which re-entered the governor hook and called the plane
  again; Chronicle swallowed the resulting recursion as a hook failure and the run went
  ungoverned (no spend, no budget trips). Plane requests now carry `chronicle.internal`, so
  Chronicle skips them.

### Changed

- The "registration" vocabulary is renamed, because nothing is registered (a run is a trace):
  `RunRegistration` is `HopAttribution`, `RunNotRegisteredError` is `NoGovernanceScopeError`,
  `bound.registration` is `bound.hop`, and `current_registration`, `bind_registration`,
  `require_registration` and `merge_registration_dims` are `current_hop`, `bind_hop`,
  `require_hop` and `merge_hop_dims`. The old names remain as aliases in 1.x.
- The example servers configure tracing (`examples/a2a/tracing.py`) and are verified end to end
  against a real control plane (`tests/e2e`): triad, research to summarize, and brief.

### Removed

- The `trajectory_hint` template: it could not be enabled and the control plane never accepted
  it ([ADR 0005](docs/adr/0005-remove-trajectory-hint.md)). A configuration naming it now fails
  with `unknown policy`. Also removed as unused: `bind_governance`, `current_bound_run` and
  `CallRequest.primary_agent_turn`.

## [1.0.0] - 2026-10-15

TokenOps 1.0 is the **governors only**: policies, budgets and halts, attached to
[Chronicle](https://github.com/theagentplane/chronicle) 1.x and the AgentPlane
[control plane](https://github.com/theagentplane/control-plane) 1.x. It stops carrying its own
server, store, UI and run model. A run is a Chronicle trace; the only identifier is `trace_id`.
Delivered as the series in [#162](https://github.com/theagentplane/tokenops/issues/162).
**Every entry is classified; the per-consumer migration is in
[docs/migration-0.4-to-1.0.md](docs/migration-0.4-to-1.0.md).**

Requires `agent-chronicle>=1.1,<2`, `agentplane-primitives==0.2.*` and a control plane `>=1.0`
(only where you run one; `>=1.0.1` to configure a `time_budget` policy there).

### Changed (breaking)

- **A run is a trace.** `run_id` is `trace_id` everywhere (attributes, parameters, ledger event
  keys, `source_run_id`). *Consumers:* rename it.
- **The TokenOps headers are removed**: `X-TokenOps-Run-Id` and `X-TokenOps-Parent-Span-Id`,
  `TRACE_ID_HEADER`, `PARENT_SPAN_ID_HEADER`, `header_trace_id`, `header_parent_span_id` and
  `tokenops.control.propagate`. Hops share a run through the W3C `traceparent` that Chronicle
  sends. *Consumers:* configure `chronicle.configure(inject_hosts=[...])` and
  `chronicle.instrument_httpx()`.
- **No run registration.** `tokenops_run` joins the Chronicle trace and builds attribution in
  memory from the hop's own `intent`, `user_dims` and `mode`; a downstream hop no longer
  inherits the entry hop's intent. `begin_entry_run`, `begin_downstream_run`,
  `begin_entry_task_run`, `mount_run_registration` and `post_run` are removed.
- **`tokenops_run(client=..., config=...)`**: `client=` is a
  `tokenops.repositories.ControlPlaneClient` (default from `CONTROL_PLANE_URL` and
  `CONTROL_PLANE_API_KEY`), `config=` is a governance dict run in process with no plane.
  `store=` is gone. *Consumers:* replace `TOKENOPS_URL` with `CONTROL_PLANE_URL`.
- **Configuration lives in the control plane.** Governance is pulled with an `ETag`; there is no
  local seed. The budget dimension `run` is `trace` and the segment key `run:<id>` is
  `trace:<id>` (config, `Budget`, `segment_key`, `concurrency_cap`). *Consumers:* change
  `dimension: run` to `dimension: trace` in governance YAML.
- **Chronicle 1.x hooks.** The governor is one `chronicle.Hook` on `chronicle.default_hooks`
  (`TokenOpsHook`); there is no `reset_session` patching. `on_enter`, `on_leave` and
  `on_crossing` take a `chronicle.CallInfo`. `Throttled` is a `chronicle.AbortCall`; `Halt` stays
  a `BaseException`. `wrap_complete` and `wrap_stream` pass `provider=` to `wrap_llm`.
- **The ledger writes only** `spent_add`, `admit`, `complete`, `halt_mark` and `halt_clear`: no
  `step` event and no idempotency key (control-plane ADR 0007 and 0009). The step window stays in
  process, so `step_cap` and `progress_guard` see this process's steps for the trace
  ([ADR 0004](docs/adr/0004-policy-state-lives-in-process-except-shared-spend.md)).
- **Failure behaviour is explicit.** A configuration fetched earlier is used when the plane is
  unreachable (WARNING `tokenops.governance_stale`); with none, or no plane and no `config=`,
  `tokenops_run` raises, so a hop never runs ungoverned. A failed synchronous ledger write
  raises and is never retried
  ([ADR 0002](docs/adr/0002-ledger-writes-are-attempted-once.md)).
- **Ledger writes are asynchronous by default.** With a plane, `spent_add` and `complete` are
  queued and sent from a background `LedgerEventWriter`; `admit` and halt writes stay
  synchronous and reads wait (bounded) for this process's own queued writes. A batch is retried
  only on a failed connect, never on an unknown outcome, and a full queue or unreachable plane
  drops and counts events (`LedgerEventWriter.stats`), so an outage can understate spend
  ([ADR 0003](docs/adr/0003-ledger-spend-writes-are-asynchronous.md)). *Consumers:*
  `tokenops_run(async_writes=False)` restores a synchronous write per crossing; call
  `tokenops.flush_ledger_writes()` before a short-lived process exits (also done at exit).
- `agent-chronicle` is `>=1.1,<2` and the active span is read with the public
  `chronicle.current_session()`.
- `python -m tokenops.demo` runs in process; it no longer launches a control plane.

### Removed (breaking)

- `tokenops.server` (the own FastAPI plane), `tokenops.ui` (Streamlit), the `streamlit` and
  `uvicorn` dependencies, `Dockerfile`, `docker-compose*.yml`, `benchmarking/`, the demo and
  asset scripts (only `scripts/sync-skills.py` stays), the example launchers and `examples/ui`,
  and the matching `make` targets. *Consumers:* run the control plane and use its web page.
- The SQLite `Store`, `HttpStore`, the 0.2 `LedgerBackend` / `HttpLedgerBackend`, the old
  `tokenops.control.client.ControlPlaneClient`, `dev_plane`, `governance_cache`, `RunRecord`,
  `Segment`, `BudgetSpec` and `PolicyInstance`. Delete any local `tokenops.db`.
- `tokenops.control.trajectory` and the `trajectory_hint` implementation. The template stays
  known and disabled (it could not be built before either); re-homing it is undecided.
- The `contract` extra no longer accepts control plane 0.x (`agentplane-control-plane>=1.0.1`).

### Added

- `tokenops.repositories.ControlPlaneClient`: a small `httpx` client for control plane 1.0:
  governance with `ETag` / `If-None-Match`, `precheck`, `events:batch`, halt get, set and clear,
  and the trace list.
- `LedgerEventWriter`, one per client and shared by every hop of a process.
- `context_compaction` savings are recorded as envelope metadata
  (`tokenops.compaction_tokens_before`, `_after`, `_saved`), because the plane stores no
  per-policy statistics.
- `tests/contract` and `tests/e2e` against a real control plane 1.x: a governed agent trips its
  budget and the halt is on the trace; two agents share one budget; a halted trace is replayed
  with the fix. A fake plane (`tests/fake_plane.py`) is verified by the same contract suite.
- Conventions: `AGENTS.md`, `docs/adr/` (ADRs 0001 to 0004), CODEOWNERS, DCO and PR-size
  checks, CodeQL, dependabot, Windows and Python 3.13 in the CI matrix, a build and wheel check,
  PEP 735 dependency groups for the dev tooling, and a `py.typed` marker.
- The documentation is rewritten for 1.0, with a migration note.

### Known limits

- `wrap_complete` and `wrap_stream` are still TokenOps wrappers around `chronicle.wrap_llm`
  ([#173](https://github.com/theagentplane/tokenops/issues/173)).
- The control plane on SQLite can answer a TokenOps agent and Chronicle writing at once with
  `database is locked` ([control-plane#28](https://github.com/theagentplane/control-plane/issues/28)).
- `src/tokenops/` is not yet split into the framework, repositories, capabilities and interfaces
  layers, and `mypy --strict` is not enforced.
- The example servers are not yet re-verified against a control plane 1.x.

## [0.4.1] - 2026-10-01

No functional changes to the library.

### Added

- Each GitHub Release now includes a CycloneDX SBOM (`agent-tokenops-<version>.cdx.json`)
  listing the resolved dependency tree of a clean install, generated by the same `sbom`
  CI job that runs on every pull request.

### Changed

- CI and release workflows pin every GitHub Action by commit SHA and are audited with
  zizmor in CI.

### Security

- The A2A example server no longer returns exception text in 500 responses.

## [0.4.0] - 2026-09-24

### Changed

- Standardize built-in policy IDs and display labels through one template registry
  and [policy glossary](docs/product/policies-index.md). Admin, Dashboard, and demo
  traces/banners show canonical policy identities; YAML keys, policy class imports, seeded
  `seed_<policy_id>` IDs, and user-configured instance IDs are unchanged
  ([theagentplane/tokenops#53](https://github.com/theagentplane/tokenops/issues/53)).
- `context_compaction` derives compaction capability from `controls.compaction_supported`
  (set by `wrap_complete`) instead of a `has_hook` config flag. The flag is removed from
  governance config — compaction works automatically when using `wrap_complete` (the
  documented integration path). A one-time warning is logged when the policy degrades to
  telemetry (no hook available).
- Chronicle schema 2.0: require `agent-chronicle>=0.5.0,<0.6`. The crossing hooks take `Input` (was `InputState`) and read `input.arguments`; `session.envelopes` replaces the `recorded_envelopes` patch (#149).

### Fixed

- Governance actions now carry optional `Action.policy_id` from the deciding
  detector, so traces report exact policy names instead of guessing from reason
  text. Standalone actions without an ID retain the legacy display fallback.
- Correct the unsupported `tool_freq` catalog reference and stale `tool_reject`
  Compose keys to `tool_fix`, without adding aliases or changing policy params.
  Keep `trajectory_hint` explicitly known-but-disabled across config, UI, and docs;
  existing instances can be disabled in Admin without changing their identity.
- Carry cache-read and reasoning tokens from native SDK responses, bundled adapters,
  and flat agent steps into disjoint `Usage` buckets, avoiding double billing while
  retaining total prompt size for context-compaction trends. Flat dispatch/step
  input and output remain inclusive totals; direct `Usage` producers must exclude
  cached/reasoning subsets from input/output (#137, thanks @kevin-lozada-santos).
  Cache-write premiums and streaming usage remain outside this change.

## [0.3.0] - 2026-09-12

### Added

- `tokenops.control.ledger_backend` — the `LedgerBackend` protocol and
  `HttpLedgerBackend` for the remote-only rewrite (#118). One interface for every
  control-plane read/write; `apply_events(list[LedgerEvent])` is the only write path
  (a future buffered backend wraps it). Targets `agentplane-control-plane` 0.2.0
  (`precheck` / `events:batch`). Not yet wired into `Ledger` / `ControlPlaneClient`.
- `tests/fakes.py::FakeLedgerBackend` (in-memory) + `tests/test_ledger_backend_contract.py`
  — parametrised over the fake and a real `control_plane.app` (in-process ASGI) so the
  fake can't drift from the plane.
- `[contract]` optional-dependency group (`agentplane-control-plane>=0.2.0`). Kept out
  of `[dev]` while the 0.2.0 line is unreleased; the plane-backed tests
  `importorskip("control_plane")`, so `[dev]`-only CI stays green.
- `Ledger.close_run(run_id)` — drops the per-process `LocalRunState`; called by
  `tokenops_run` on scope exit so a long-lived / shared-governor process does not
  accumulate per-run window state (#115).
- `PolicyInstance.data_scope` (`local` | `global`, default `local`) — which tier a
  policy's detector reads: Tier-1 `LocalRunState` cache, or the plane's authoritative
  state via `precheck` (#118). Persisted (`policy_instances.data_scope`, additive
  migration) and round-tripped through `governance_config_for`; not yet consumed by
  `build_governor` — the Governor doesn't group detectors by scope until the
  `LedgerBackend` rewire lands.
- `Ledger(backend=...)` — routes every write through `LedgerBackend.apply_events` and
  every spend/inflight/halt read through `read_state` (`precheck`), alongside the
  existing `store=`/in-memory modes (mutually exclusive with `store`) (#118).
  `step`/`spent_add` batch together per crossing so the ack's `totals` cover the run
  total in one round trip; `admit`/`complete`/`halt_mark`/`halt_clear` are separate
  one-shot writes. `velocity`/`recent`/`window`/`step_count` stay Tier-1-only (never a
  backend round trip) — those are inherently local, per-process reads. Not yet wired
  into `build_governor`/`ControlPlaneClient`; `tests/test_ledger_backend_mode.py`
  exercises it directly against `FakeLedgerBackend`, including two `Ledger` instances
  sharing one backend (the cross-process case).
- `tokenops.control.dev_plane` — launches a real `agentplane-control-plane` on a real
  localhost TCP port, in-process. Used by `tokenops.demo` (below) and by
  `tests/conftest.py::live_plane_url` for tests that must exercise
  `ControlPlaneClient.from_env()` itself (an in-process ASGI app isn't reachable that
  way — `from_env()` builds its own plain `httpx.Client`).

### Changed

- **tokenops has no ledger of its own anymore (#118) — `ControlPlaneClient.from_env()`
  requires `CONTROL_PLANE_URL`/`TOKENOPS_URL` and raises if neither is set.** There is
  no more `TOKENOPS_EMBEDDED` env var and no code path left that silently falls back to
  a local SQLite ledger; `build_governor`/`tokenops_run` construct `Ledger(backend=...)`
  (an `HttpLedgerBackend`, i.e. real `precheck`/`events:batch` traffic to the plane) for
  every live run. The `store=` constructor kwarg on `ControlPlaneClient`/`tokenops_run`
  remains as an explicit, visible test-only escape hatch (dependency injection for unit
  tests that don't want a running plane) — it is never reachable from `from_env()`, so
  no environment misconfiguration can select it.
- `should_mount_run_registration()` always returns `False` now — registration is
  always centralized on the plane; there's no embedded mode left for an agent to
  self-host `POST /v1/runs` under.
- `tokenops.demo` (`python -m tokenops.demo`) launches a real control plane in-process
  (`tokenops.control.dev_plane`) instead of using the now-removed embedded ledger, and
  configures its budget/policy over the plane's own HTTP API (`PUT /v1/budgets` /
  `PUT /v1/policies`) — the zero-setup promise holds, but needs
  `agentplane-control-plane` importable (`pip install "agent-tokenops[contract]"` today,
  or once released; otherwise point `CONTROL_PLANE_URL` at a plane you're already
  running).
- CI now installs `agentplane-control-plane` straight from the control-plane repo
  (`git+https://github.com/theagentplane/control-plane@main`) in addition to
  `.[dev,contract]` — the `[contract]` tests and the `tests/examples/` e2e suite
  (`tests/conftest.py::live_plane_url`) now actually run a real control plane in CI
  instead of silently skipping; they're load-bearing coverage now, not optional.
- `tests/examples/test_bench_e2e.py` and `tests/examples/test_triad_e2e.py` now
  configure their policies/budgets on a real, in-process control plane
  (`live_plane_url`) over its own HTTP API (`PUT /v1/budgets` / `PUT /v1/policies`)
  instead of a local `Store` under `TOKENOPS_EMBEDDED=1` — these are now the concrete
  demonstration that governance policies configured on the plane reach a live,
  multi-agent run and HALT/steer it (step_cap, cost_budget, output_runaway CANCEL+RETRY,
  tool_output_cap deep swap), not just that the plumbing compiles.

- `Ledger`'s `RunState` renamed `LocalRunState` (#118, locked decision #9) — makes the
  two-tier model explicit ahead of the `LedgerBackend` rewire: this is the per-process
  Tier-1 cache, not the plane's authoritative `run_state`.
- `Ledger.record` no longer writes a zero-delta spend row for non-priced crossings
  (tool calls, un-rolled-up delegates) — a free crossing is a _step_, not spend. The
  cost ledger only moves on priced events (#118).
- **`tests/examples/` (`e2e`-marked) is now part of the default test run and CI**
  (`addopts` narrowed from `-m 'not e2e and not live'` to `-m 'not live'`). These are
  the only tests that drive real servers with real `Governor`/policy HALT/MUTATE
  decisions and a real multi-agent shared ledger — none of the 10 non-`live` ones need
  a network call or API key. Fixes #127: two had gone stale against intentional
  attribution-hardening changes (`28337d1`) without anyone noticing, because they were
  excluded from CI.
  - `test_triad_e2e.py::test_triad_pipeline_completes_with_ledger` — the agent's own
    `intent` (via `instrument_app`) wins over a payload-supplied one; the test asserted
    the old (pre-hardening) precedence.
  - `test_triad_e2e.py::test_triad_cost_not_double_counted_without_parent_rollup` —
    patched a `build_price_book` binding on the wrong module; pricing is resolved in
    `tokenops.control.run`, not re-imported into each example server.
  - `tests/examples/test_bench_e2e.py::test_run_dims_persisted_for_segmentation` →
    renamed `test_run_dims_only_allowlisted_payload_keys_persist` and rewritten to
    assert the intended contract: only allow-listed payload keys (`user_id`/`user`)
    reach `RunRecord.dims`; an arbitrary tag must **not** leak into segmentation
    (`attribution._PAYLOAD_USER_DIM_ALLOWLIST`). The old assertion expected the
    opposite of the hardened, intended behavior.

## [0.2.1] - 2026-09-04

### Changed

- Add configurable short timeout (default 2.0s) for agent card fetch and health checks (#86, thanks [@HeaTTap](https://github.com/HeaTTap))
- Pin `streamlit` to `>=1.38,<2` instead of an unbounded lower-bound-only range (#84, thanks [@SurajPatelPro](https://github.com/SurajPatelPro))
- Declare `pytest-asyncio` as a dev dependency so `make test` passes on a fresh clone

## [0.2.0] - 2026-08-14

### Added

- **HTTP store** when `CONTROL_PLANE_URL` or `TOKENOPS_URL` is set: runs, governance,
  ledger, and run-records go to the AgentPlane control plane over HTTP (`HttpStore`).
  No local SQLite in that mode. `CONTROL_PLANE_API_KEY` / `TOKENOPS_API_KEY` are sent
  as Bearer on those requests.

## [0.1.3] - 2026-07-24

### Fixed

- `register_run` now upserts a dashboard `runs` row so Admin list/detail show the run
  without a separate `create_run`. Ledger spend overlays `cost_micros`; halt/clear
  keep the dashboard row in sync.

## [0.1.2] - 2026-07-24

### Added

- LLM-kind Chronicle `@boundary` / `wrap_llm` runs **pre_call** via `session.on_enter`
  (and ledger admit/complete via `on_leave`). A bare `@boundary(..., kind="llm")` under
  `tokenops_run` is enough for worst-case halt / output-cap MUTATE — no `wrap_complete`
  required. `wrap_complete` still works and opts out of the double pre_call.

### Changed

- Require `agent-chronicle>=0.3.0` (on_enter / on_leave hooks).

## [0.1.1] - 2026-07-24

### Changed

- Require `agent-chronicle>=0.2.0` (was `>=0.1.3`).
- Harden integration UX: ambient run scope and Chronicle `wrap_llm` dispatch for
  `wrap_complete` / streaming paths.

### Added

- Onboarding guide (`docs/guides/onboarding.md`) with prereqs, FAQ, and current limits.
- Broader `wrap_complete` integration coverage for seeded policies.

## [0.1.0] - 2026-07-23

### Added

- Initial PyPI package (`agent-tokenops`): control plane (`python -m tokenops.server`),
  SDK (`wrap_complete`, ledger/policies, Chronicle crossing hook), and Admin UI.
- Default governance seed shipped as package data (`tokenops/config/default.yaml`).
