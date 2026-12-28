---
name: tokenops-saver
description: TokenOps saver mode for Copilot CLI. Run when the user types /tokenops-saver with on, off, status, set, cap, trim or mcp (which MCP servers it switched off and would switch off; mcp restore <name>|all turns them back on).
---

Run the TokenOps CLI once, with the user's words after /tokenops-saver (default: status).
A spend cap is `cap <dollars> [session|day|week|<N>h] [now] [project] [model <name>]`, `cap +<dollars>`
(go on after a cap was reached) or `cap off [number]`.
SKILL_DIR is the absolute folder that holds this SKILL.md;
write it out in full, with forward slashes:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd saver status`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" saver status`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" saver status`

Do not look for other paths or try other commands. If Copilot asks to allow the path, that is
the plugin's own folder.
Show the output to the user exactly as printed, in a code block, and
add nothing else.
