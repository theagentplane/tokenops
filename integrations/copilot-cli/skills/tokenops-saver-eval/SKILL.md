---
name: tokenops-saver-eval
description: What each TokenOps saver saved or cost in Copilot CLI. Run only when the user types /tokenops-saver-eval or asks what TokenOps savers saved or cost.
---

Run the TokenOps CLI once.
SKILL_DIR is the absolute folder that holds this SKILL.md;
write it out in full, with forward slashes:

- Windows (PowerShell): `SKILL_DIR/../../bin/tokenops.cmd saver-eval`
  (only if the path has a space: `& "SKILL_DIR/../../bin/tokenops.cmd" saver-eval`)
- macOS and Linux: `python3 "SKILL_DIR/../../scripts/tokenops_cli.py" saver-eval`

Do not look for other paths or try other commands. If Copilot asks to allow the path, that is
the plugin's own folder.
Show the output to the user exactly as printed, in a code block. Do not add or recompute numbers. If
it names savers that cost extra, ask the user whether to turn them off, and stop there. Only after
the user says yes, run the same command with `saver set <those savers> off` in place of `saver-eval`,
and show its output. If it names none, do not suggest turning anything off.
