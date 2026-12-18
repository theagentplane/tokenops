---
name: saver-eval
description: What each TokenOps saver saved or cost in Codex. Run only when the user types $tokenops:saver-eval or asks what TokenOps savers saved or cost.
---

Run the TokenOps CLI once. Run it from this skill's folder (the folder that holds this SKILL.md):

- Windows: `..\..\bin\tokenops.cmd saver-eval`
- macOS and Linux: `python3 ../../scripts/tokenops_cli.py saver-eval`

On Windows the launcher finds a real `python.exe`, since Codex's sandbox cannot start the Microsoft
Store `python` alias. Do not try other commands. If it fails with a sandbox or permission error,
run the same command again at once with escalated permissions (outside the sandbox), with the
justification "TokenOps reads your Codex session logs". If it says Python is missing, tell the
user to install Python 3.9 or newer.

Show the output to the user exactly as printed. Do not add or recompute numbers. If it names savers that
cost extra, ask the user whether to turn them off, and stop there. Only after the user says yes, run the
same command with `saver set <those savers> off` in place of `saver-eval`, and show its output. If it
names none, do not suggest turning anything off.
