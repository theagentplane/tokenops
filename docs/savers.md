# Savers

A saver is a small helper that makes your agent use fewer tokens, or stops it before it spends too much.
Each one works by itself, and you choose which ones run.

## Start here

1. [Install TokenOps in your agent](../README.md#-supported-agents).
2. Turn on saver mode with `saver on`. The everyday savers are now on; nothing runs before you do this.
3. Add a spend cap if you want one, for example `saver cap 5` for $5.

Open your agent to see the commands:

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver on` | Turn on saver mode |
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver status` | See every saver and its setting |
| `/tokenops:saver off` | Turn it all off |

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver on` | Turn on saver mode |
| `$tokenops:saver cap 5` | Stop this session at $5 |
| `$tokenops:saver status` | See every saver and its setting |
| `$tokenops:saver off` | Turn it all off |

Codex runs the savers only after you trust the TokenOps hooks: Settings > Hooks, or `/hooks` in the terminal. It asks again after every update. Allow the command when Codex asks to run it outside the sandbox.

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver on` | Turn on saver mode |
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver status` | See every saver and its setting |
| `/tokenops:saver off` | Turn it all off |

</details>

<details>
<summary><b>Antigravity</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver on` | Turn on saver mode |
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver status` | See every saver and its setting |
| `/tokenops:saver off` | Turn it all off |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver on` | Turn on saver mode |
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver status` | See every saver and its setting |
| `/tokenops-saver off` | Turn it all off |

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver on` | Turn on saver mode |
| `/tokenops-saver cap 5 day` | Hold messages at $5 today |
| `/tokenops-saver status` | See every saver and its setting |
| `/tokenops-saver off` | Turn it all off |

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver on` | Turn on saver mode |
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver status` | See every saver and its setting |
| `/tokenops:saver off` | Turn it all off |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver on` | Turn on saver mode |
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver status` | See every saver and its setting |
| `/tokenops-saver off` | Turn it all off |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver on` | Turn on saver mode |
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver status` | See every saver and its setting |
| `/tokenops-saver off` | Turn it all off |

</details>

## All savers

| Saver | What it does | When saver mode is on | Agents |
|---|---|---|---|
| [**Spend caps**](#spend-caps) | Stops the agent when it has spent what you allow | Once you set an amount | All nine |
| [**Resume guard**](#resume-guard) | Warns before an expensive message after a break | On | All but GitHub Copilot |
| [**Smart RTK**](#smart-rtk) | Makes shell output shorter | On, if RTK is installed | All nine |
| [**Output trim**](#output-trim) | Cuts very large tool results | On | All but Antigravity |
| [**Loop guard**](#loop-guard) | Stops an agent that repeats itself | On | All but Antigravity |
| [**Code comments hidden**](#code-comments-hidden) | Hides comments and docstrings in code the agent reads | Off | All but Antigravity |
| [**Unused MCP servers**](#unused-mcp-servers) | Switches off MCP servers you never call | Off | All but Cursor and Pi |
| [**Unused skills**](#unused-skills) | Lists skills you never use by name only | Off | Claude Code only |
| [**Keep-warm**](#keep-warm) | Keeps the cache alive while you are away | Off | Claude Code only |
| [**Caveman**](#caveman) | Asks for shorter replies | Off | Claude Code only |

Three things hold for all of them: they run on your machine, they send nothing to TokenOps, and if one
fails, your agent carries on without it.

## Spend caps

You set an amount in dollars. When the agent has spent it, it stops, even in the middle of an overnight run.

- The tool that is running finishes. Every later one is refused, and the agent sums up what is done and what is left.
- Your messages are held until you type `cap +5` ($5 more) or `cap off`. The agent cannot lift its own cap.
- You can set several caps at once: per session, day, week or the next hours, for one project or one model.

Amounts are at API list prices. Spend goes past the cap by about one model call.

Setting name: `cap`. Default: once you set an amount.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver cap +5` | Go on, $5 more from now |
| `/tokenops:saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops:saver cap 10 8h` | The next 8 hours |
| `/tokenops:saver cap 10 session now` | This session, counting from now |
| `/tokenops:saver cap 20 week project` | This folder only |
| `/tokenops:saver cap 5 day model opus` | Models named opus only |
| `/tokenops:saver status` | See your caps, numbered |
| `/tokenops:saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver cap 5` | Stop this session at $5 |
| `$tokenops:saver cap +5` | Go on, $5 more from now |
| `$tokenops:saver cap 5 day` | All sessions, per day (or week) |
| `$tokenops:saver cap 10 8h` | The next 8 hours |
| `$tokenops:saver cap 10 session now` | This session, counting from now |
| `$tokenops:saver cap 20 week project` | This folder only |
| `$tokenops:saver cap 5 day model opus` | Models named opus only |
| `$tokenops:saver status` | See your caps, numbered |
| `$tokenops:saver cap off 2` | Remove cap 2 (`cap off` removes all) |

Codex's own hosted tools, such as web search, cannot be refused. `codex exec` shows no reason when a message is held: the turn is empty.

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver cap +5` | Go on, $5 more from now |
| `/tokenops:saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops:saver cap 10 8h` | The next 8 hours |
| `/tokenops:saver cap 10 session now` | This session, counting from now |
| `/tokenops:saver cap 20 week project` | This folder only |
| `/tokenops:saver cap 5 day model opus` | Models named opus only |
| `/tokenops:saver status` | See your caps, numbered |
| `/tokenops:saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

<details>
<summary><b>Antigravity</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver cap +5` | Go on, $5 more from now |
| `/tokenops:saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops:saver cap 10 8h` | The next 8 hours |
| `/tokenops:saver cap 10 session now` | This session, counting from now |
| `/tokenops:saver cap 20 week project` | This folder only |
| `/tokenops:saver cap 5 day model opus` | Models named opus only |
| `/tokenops:saver status` | See your caps, numbered |
| `/tokenops:saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver cap +5` | Go on, $5 more from now |
| `/tokenops-saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops-saver cap 10 8h` | The next 8 hours |
| `/tokenops-saver cap 10 session now` | This session, counting from now |
| `/tokenops-saver cap 20 week project` | This folder only |
| `/tokenops-saver cap 5 day model opus` | Models named opus only |
| `/tokenops-saver status` | See your caps, numbered |
| `/tokenops-saver cap off 2` | Remove cap 2 (`cap off` removes all) |

Copilot cannot hold a message, so yours still reach the model, one call each. Tool calls are refused.

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver cap 5 day` | Hold messages at $5 today |
| `/tokenops-saver cap +5` | Go on, $5 more from now |
| `/tokenops-saver cap 20 week project` | This folder, per week |
| `/tokenops-saver cap 5 day model opus` | Models named opus |
| `/tokenops-saver cap 10 8h` | The next 8 hours |
| `/tokenops-saver status` | See your caps, numbered |
| `/tokenops-saver cap off 2` | Remove cap 2 (`cap off` removes all) |

Cursor reports tokens only when a turn ends, so a cap works between messages. It cannot stop a run that is under way.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver cap 5` | Stop this session at $5 |
| `/tokenops:saver cap +5` | Go on, $5 more from now |
| `/tokenops:saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops:saver cap 10 8h` | The next 8 hours |
| `/tokenops:saver cap 10 session now` | This session, counting from now |
| `/tokenops:saver cap 20 week project` | This folder only |
| `/tokenops:saver cap 5 day model opus` | Models named opus only |
| `/tokenops:saver status` | See your caps, numbered |
| `/tokenops:saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver cap +5` | Go on, $5 more from now |
| `/tokenops-saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops-saver cap 10 8h` | The next 8 hours |
| `/tokenops-saver cap 10 session now` | This session, counting from now |
| `/tokenops-saver cap 20 week project` | This folder only |
| `/tokenops-saver cap 5 day model opus` | Models named opus only |
| `/tokenops-saver status` | See your caps, numbered |
| `/tokenops-saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver cap 5` | Stop this session at $5 |
| `/tokenops-saver cap +5` | Go on, $5 more from now |
| `/tokenops-saver cap 5 day` | All sessions, per day (or week) |
| `/tokenops-saver cap 10 8h` | The next 8 hours |
| `/tokenops-saver cap 10 session now` | This session, counting from now |
| `/tokenops-saver cap 20 week project` | This folder only |
| `/tokenops-saver cap 5 day model opus` | Models named opus only |
| `/tokenops-saver status` | See your caps, numbered |
| `/tokenops-saver cap off 2` | Remove cap 2 (`cap off` removes all) |

</details>

## Resume guard

Your agent keeps the conversation in a cache for a short time. After a longer break, the next message pays for the whole conversation again. This saver holds that message once and shows the cost.

- Send the same message again to go on anyway.
- Or take the cheaper move it suggests, such as compacting the conversation or starting a new one.

Setting name: `resume_guard`. Default: on.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set resume_guard off` | Turn it off |
| `/tokenops:saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver set resume_guard off` | Turn it off |
| `$tokenops:saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set resume_guard off` | Turn it off |
| `/tokenops:saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Antigravity</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set resume_guard off` | Turn it off |
| `/tokenops:saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set resume_guard off` | Turn it off |
| `/tokenops-saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set resume_guard off` | Turn it off |
| `/tokenops:saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set resume_guard off` | Turn it off |
| `/tokenops-saver set resume_guard on` | Turn it back on |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set resume_guard off` | Turn it off |
| `/tokenops-saver set resume_guard on` | Turn it back on |

</details>

## Smart RTK

Runs shell commands through [RTK](https://github.com/rtk-ai/rtk), which prints a compact version of their output (`git status` becomes `rtk git status`).

- File reads, diffs and the test run after a failing one are left as they are, because the agent needs them exactly.

Install RTK first: without it, this saver does nothing.

Setting name: `rtk`. Default: on, if RTK is installed.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set rtk off` | Turn it off |
| `/tokenops:saver set rtk on` | Turn it back on |

If RTK's own hook is installed, remove it to let TokenOps decide; until then this saver stays off.

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver set rtk off` | Turn it off |
| `$tokenops:saver set rtk on` | Turn it back on |

Off on Windows for now: Codex runs commands there as a separate user, and RTK stops with an error.

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set rtk off` | Turn it off |
| `/tokenops:saver set rtk on` | Turn it back on |

</details>

<details>
<summary><b>Antigravity</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set rtk off` | Turn it off |
| `/tokenops:saver set rtk on` | Turn it back on |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set rtk off` | Turn it off |
| `/tokenops-saver set rtk on` | Turn it back on |

In PowerShell, only plain calls of programs such as `git` or `npm` are rewritten.

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set rtk off` | Turn it off |
| `/tokenops-saver set rtk on` | Turn it back on |

In PowerShell, only plain calls of programs such as `git` or `npm` are rewritten.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set rtk off` | Turn it off |
| `/tokenops:saver set rtk on` | Turn it back on |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set rtk off` | Turn it off |
| `/tokenops-saver set rtk on` | Turn it back on |

In PowerShell, only plain calls of programs such as `git` or `npm` are rewritten.

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set rtk off` | Turn it off |
| `/tokenops-saver set rtk on` | Turn it back on |

With Pi's optional `powershell` tool, only plain calls of programs such as `git` are rewritten.

</details>

## Output trim

A tool result over about 8,000 tokens is cut to its start and end, with a note that tells the agent how to read the rest.

Setting name: `trim`. Default: on.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops:saver trim off` | Turn it off |

Claude Code already cuts shell output at about 30,000 characters, so set a smaller size such as 4,000 to trim it more. File reads are left whole; Claude is told to read less next time.

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `$tokenops:saver trim off` | Turn it off |

Output of a command that Codex runs from a script is left whole. Codex is told to read less next time.

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops:saver trim off` | Turn it off |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops-saver trim off` | Turn it off |

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops-saver trim off` | Turn it off |

Only MCP results can be cut. For Cursor's own tools, the agent is told to read a narrower part next time.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver trim 3000` | Cut results over 3,000 tokens (2,500 or more) |
| `/tokenops:saver trim off` | Turn it off |

Qwen Code already cuts shell output at about 25,000 characters, so set a smaller size such as 3,000 to trim it more.

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops-saver trim off` | Turn it off |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver trim 4000` | Cut results over 4,000 tokens (2,500 or more) |
| `/tokenops-saver trim off` | Turn it off |

</details>

## Loop guard

When the agent repeats a call that keeps returning the same thing, it is told so, and then its turn is stopped.

Setting name: `loop_guard`. Default: on.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set loop_guard off` | Turn it off |
| `/tokenops:saver set loop_guard on` | Turn it back on |

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver set loop_guard off` | Turn it off |
| `$tokenops:saver set loop_guard on` | Turn it back on |

Codex ignores the stop for a command in a script, so there it is told to stop and ask you.

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set loop_guard off` | Turn it off |
| `/tokenops:saver set loop_guard on` | Turn it back on |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set loop_guard off` | Turn it off |
| `/tokenops-saver set loop_guard on` | Turn it back on |

Copilot is told, but its turn is not stopped.

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set loop_guard off` | Turn it off |
| `/tokenops-saver set loop_guard on` | Turn it back on |

The agent is told, but its turn is not stopped.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set loop_guard off` | Turn it off |
| `/tokenops:saver set loop_guard on` | Turn it back on |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set loop_guard off` | Turn it off |
| `/tokenops-saver set loop_guard on` | Turn it back on |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set loop_guard off` | Turn it off |
| `/tokenops-saver set loop_guard on` | Turn it back on |

</details>

## Code comments hidden

Comments and docstrings are left out of code the agent reads, so each read is smaller. Your files are not changed.

Leave it off when the agent needs the comments to do the work.

Setting name: `prune`. Default: off.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set prune on` | Turn it on |
| `/tokenops:saver set prune off` | Turn it off |

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver set prune on` | Turn it on |
| `$tokenops:saver set prune off` | Turn it off |

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set prune on` | Turn it on |
| `/tokenops:saver set prune off` | Turn it off |

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set prune on` | Turn it on |
| `/tokenops-saver set prune off` | Turn it off |

</details>

<details>
<summary><b>Cursor</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set prune on` | Turn it on |
| `/tokenops-saver set prune off` | Turn it off |

Only code that comes back from an MCP tool can be shortened; for Cursor's own tools the agent gets a note instead.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set prune on` | Turn it on |
| `/tokenops:saver set prune off` | Turn it off |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set prune on` | Turn it on |
| `/tokenops-saver set prune off` | Turn it off |

</details>

<details>
<summary><b>Pi</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver set prune on` | Turn it on |
| `/tokenops-saver set prune off` | Turn it off |

</details>

## Unused MCP servers

Every MCP server you have set up can add its tools to each call. At a session's start, this saver switches off the ones you have had for 7 days and not called.

- It tells you what it did, and it takes effect from the next session.
- A server you bring back is left alone for 14 days.

Setting name: `mcp`. Default: off.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver mcp` | See what it would do; changes nothing |
| `/tokenops:saver set mcp on` | Turn it on |
| `/tokenops:saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops:saver set mcp off` | Turn it off |

Also switches off a server whose last 10 starts all failed. Claude Code may say a server is "blocked by enterprise policy": that is its wording for this setting. Plugin servers are not covered.

</details>

<details>
<summary><b>Codex</b></summary>

| Type | What happens |
|---|---|
| `$tokenops:saver mcp` | See what it would do; changes nothing |
| `$tokenops:saver set mcp on` | Turn it on |
| `$tokenops:saver mcp restore <name>` | Bring a server back (or all) |
| `$tokenops:saver set mcp off` | Turn it off |

</details>

<details>
<summary><b>Gemini CLI</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver mcp` | See what it would do; changes nothing |
| `/tokenops:saver set mcp on` | Turn it on |
| `/tokenops:saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops:saver set mcp off` | Turn it off |

A server you do use is cut to the tools you called.

</details>

<details>
<summary><b>Antigravity</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver mcp` | See what it would do; changes nothing |
| `/tokenops:saver set mcp on` | Turn it on |
| `/tokenops:saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops:saver set mcp off` | Turn it off |

Antigravity shows nothing at a session's start, so the next TokenOps command tells you what changed.

</details>

<details>
<summary><b>GitHub Copilot</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver mcp` | See what it would do; changes nothing |
| `/tokenops-saver set mcp on` | Turn it on |
| `/tokenops-saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops-saver set mcp off` | Turn it off |

Copilot shows nothing at a session's start, so the next TokenOps command tells you what changed.

</details>

<details>
<summary><b>Qwen Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver mcp` | See what it would do; changes nothing |
| `/tokenops:saver set mcp on` | Turn it on |
| `/tokenops:saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops:saver set mcp off` | Turn it off |

</details>

<details>
<summary><b>opencode</b></summary>

| Type | What happens |
|---|---|
| `/tokenops-saver mcp` | See what it would do; changes nothing |
| `/tokenops-saver set mcp on` | Turn it on |
| `/tokenops-saver mcp restore <name>` | Bring a server back (or all) |
| `/tokenops-saver set mcp off` | Turn it off |

</details>

## Unused skills

Claude Code sends every skill's description with every call. This saver lists the ones you have not used in 30 days by name only.

- They still work. One that you or Claude uses gets its description back.
- Claude may pick a skill less often on its own when it sees only the name.

Setting name: `skills`. Default: off.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver skills` | See what it would do; changes nothing |
| `/tokenops:saver set skills on` | Turn it on |
| `/tokenops:saver skills restore <name>` | Bring a description back (or all) |
| `/tokenops:saver set skills off` | Turn it off |

Takes effect from the next session. Skills of marketplace plugins are not covered: turn those off in `/plugin`.

</details>

## Keep-warm

Sends a short message shortly before the 1-hour cache expires, so that coming back does not pay for the whole conversation again.

- Each ping uses a little of your plan or API credit. It sends only as many as would have paid off over your own past breaks.
- It stops once a spend cap is reached.

Setting name: `keepwarm`. Default: off.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set keepwarm on` | Turn it on |
| `/tokenops:saver set keepwarm off` | Turn it off |

The session must stay open and the machine awake. It does nothing with a 5-minute cache, the default on an API key.

</details>

## Caveman

Loads the rules of [caveman](https://github.com/JuliusBrussee/caveman) at a session's start, so Claude answers in fewer words.

Install caveman first.

Setting name: `caveman`. Default: off.

**How to use it in**

<details>
<summary><b>Claude Code</b></summary>

| Type | What happens |
|---|---|
| `/tokenops:saver set caveman on` | Turn it on |
| `/tokenops:saver set caveman off` | Turn it off |

Set caveman's own default to off (`CAVEMAN_DEFAULT_MODE=off`), so that this setting decides.

</details>

## Is a saver worth it?

Set a saver to `ab` and it runs in a random half of your new sessions. TokenOps then compares the two halves
and shows what the saver saved or cost you. Give it at least 10 sessions on each side.
Spend caps, unused MCP servers and unused skills cannot be tested this way.

| Agent | Test a saver | See the result |
|---|---|---|
| Claude Code, Gemini CLI, Antigravity, Qwen Code | `/tokenops:saver set rtk ab` | `/tokenops:saver-eval` |
| Codex | `$tokenops:saver set rtk ab` | `$tokenops:saver-eval` |
| GitHub Copilot, Cursor, opencode, Pi | `/tokenops-saver set rtk ab` | `/tokenops-saver-eval` |
