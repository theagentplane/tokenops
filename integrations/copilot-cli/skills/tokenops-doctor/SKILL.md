---
name: tokenops-doctor
description: Why am I hitting my Copilot limit? Run when the user asks where their Copilot usage, AI credits or tokens go, why they hit a limit, or types /tokenops-doctor (optionally with a number of days).
---

Run the TokenOps CLI once, with the number of days the user gave, or 7.
SKILL_DIR is the absolute folder that holds this SKILL.md;
write it out in full, with forward slashes:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd doctor 7 --format markdown`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" doctor 7 --format markdown`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" doctor 7 --format markdown`

If the user asks for the card or types `--card`, add `--card` at the end of the command.
If the user asks about one session or types `--session`, add `--session last` (their latest
session) or `--session <ID>` with an ID from the report's sessions table.

Do not look for other paths or try other commands. If Copilot asks to allow the path, that is
the plugin's own folder.
If it says Python is missing, tell the user to install Python 3.9 or
newer from python.org.

Show the output to the user exactly as printed. It is Markdown: do not put it in a code
block. Do not recompute numbers or promise savings it does not show, and add nothing after it:
it already says which change to make first.
