---
name: tokenops-prices
description: How old TokenOps' model prices are, and refresh them. Run when the user types /tokenops-prices with status, refresh, auto on or auto off.
---

Run the TokenOps CLI once, with the user's words after /tokenops-prices (default: status).
SKILL_DIR is the absolute folder that holds this SKILL.md;
write it out in full, with forward slashes:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd prices status`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" prices status`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" prices status`

Do not look for other paths or try other commands. If Cursor asks to allow the command, that is
the plugin's own folder.
Show the output to the user exactly as printed, in a code block, and
add nothing else.
