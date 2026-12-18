---
name: saver
description: TokenOps saver mode for Codex, like Low Power Mode for your limit. Run when the user types $tokenops:saver with on, off, status, set, trim or cap, or asks to turn TokenOps saver mode on or off or to set a spend cap.
---

Run the TokenOps CLI with what the user typed after the command: `on`, `off`, `status` (the default),
`cap <dollars> [day|session]`, `cap off`, `trim <tokens>` or `set <saver> on|off|ab`. Replace `status` below with it.
Run it from this skill's folder (the folder that holds this SKILL.md):

- Windows: `..\..\bin\tokenops.cmd saver status`
- macOS and Linux: `python3 ../../scripts/tokenops_cli.py saver status`

On Windows the launcher finds a real `python.exe`, since Codex's sandbox cannot start the Microsoft
Store `python` alias. Do not try other commands. If it fails with a sandbox or permission error,
run the same command again at once with escalated permissions (outside the sandbox), with the
justification "TokenOps reads your Codex session logs". If it says Python is missing, tell the
user to install Python 3.9 or newer.

Show the output to the user exactly as printed. Do not add anything else.
