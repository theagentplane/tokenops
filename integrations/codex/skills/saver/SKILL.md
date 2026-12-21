---
name: saver
description: TokenOps saver mode for Codex, like Low Power Mode for your limit. Run when the user types $tokenops:saver with on, off, status, set, trim, cap, mcp-off or mcp-on, or asks to turn TokenOps saver mode on or off or to set a spend cap.
---

Run the TokenOps CLI once, with what the user typed after the command: `on`, `off`, `status` (the
default), `cap <dollars> [day|session]`, `cap off`, `trim <tokens>`, `set <saver> on|off|ab`, `mcp-off [days] [apply <name>...|all]` (MCP servers
not called in N days: a dry run, or turn the named ones off) or `mcp-on [<name>...|all]`.
Replace `status` below with it.

SKILL_DIR is the absolute folder that holds this SKILL.md. Write it out in full, with forward
slashes, so the command works from any folder and outside the sandbox:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd saver status`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" saver status`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" saver status`

Do not look for other paths or try other commands. On Windows the launcher finds a real
`python.exe`, since Codex's sandbox cannot start the Microsoft Store `python` alias. If it says
Python is missing, tell the user to install Python 3.9 or newer.

Every choice but `status` saves TokenOps' settings in ~/.tokenops/codex, which Codex's sandbox
cannot write, so run it with escalated permissions (outside the sandbox) on the first try, with the
justification "TokenOps saves saver mode in ~/.tokenops/codex" (for `mcp-off ... apply` and
`mcp-on`: "TokenOps turns MCP servers off or on in ~/.codex/config.toml"). Run `status` in the sandbox; if it
fails with a sandbox or permission error, run it again at once with escalated permissions.

Show the output to the user exactly as printed. Do not add anything else.
