---
name: prices
description: How old TokenOps' model prices are, and refresh them. Run when the user types $tokenops:prices with status, refresh, auto on or auto off.
---

Run the TokenOps CLI with what the user asked (`status`, `refresh`, `auto on` or `auto off`; default `status`).
Run it from this skill's folder (the folder that holds this SKILL.md):

- Windows: `..\..\bin\tokenops.cmd prices status`
- macOS and Linux: `python3 ../../scripts/tokenops_cli.py prices status`

On Windows the launcher finds a real `python.exe`, since Codex's sandbox cannot start the Microsoft
Store `python` alias. Do not try other commands. If it fails with a sandbox or permission error,
run the same command again at once with escalated permissions (outside the sandbox), with the
justification "TokenOps reads your Codex session logs". If it says Python is missing, tell the
user to install Python 3.9 or newer.

Show the output to the user exactly as printed. Do not add anything else.
