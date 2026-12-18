---
name: tokenops-send-diagnostics
description: Diagnostics for the TokenOps maintainers, reviewed before anything is sent. Run only when the user types /tokenops-send-diagnostics, with start, stop, review, send or discard.
---

Run the TokenOps CLI once, with the user's words after /tokenops-send-diagnostics (default: status).
SKILL_DIR is the absolute folder that holds this SKILL.md;
write it out in full, with forward slashes:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd send-diagnostics status`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" send-diagnostics status`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" send-diagnostics status`

Do not look for other paths or try other commands. If Cursor asks to allow the command, that is
the plugin's own folder.
Show the output to the user exactly as printed, in a code block, and add nothing else. Run `send` only
when the user's own message is this command with the word `send`. Never suggest it, never run it after
`review` on your own, and never read or open the files it names.
