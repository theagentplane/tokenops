---
name: doctor
description: Why am I hitting my Codex limit? Run when the user asks where their Codex usage or tokens go, why they hit a limit, or types $tokenops:doctor (optionally with a number of days).
---

Run the TokenOps CLI with the number of days the user gave, or 7.
Run it from this skill's folder (the folder that holds this SKILL.md):

- Windows: `..\..\bin\tokenops.cmd doctor 7 --color never`
- macOS and Linux: `python3 ../../scripts/tokenops_cli.py doctor 7 --color never`

If the user asks for the card or types `--card`, add `--card` at the end of the command.
If the user asks about one session or types `--session`, add `--session last` (their latest
session) or `--session <ID>` with an ID from the report's sessions table.

On Windows the launcher finds a real `python.exe`, since Codex's sandbox cannot start the Microsoft
Store `python` alias. Do not try other commands. If it fails with a sandbox or permission error,
run the same command again at once with escalated permissions (outside the sandbox), with the
justification "TokenOps reads your Codex session logs". If it says Python is missing, tell the
user to install Python 3.9 or newer.

Show the output to the user exactly as printed, inside a code block. Do not recompute numbers or
promise savings it does not show. Then say in one sentence which change to make first.
