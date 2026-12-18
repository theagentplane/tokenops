---
name: send-diagnostics
description: Diagnostics for the TokenOps maintainers, reviewed before anything is sent. Run only when the user types $tokenops:send-diagnostics, with start, stop, review, send or discard.
---

Run the TokenOps CLI with what the user typed after the command: `start <days>d`, `stop`, `review`,
`send`, `discard` or `status` (the default). Replace `status` below with it.
Run it from this skill's folder (the folder that holds this SKILL.md):

- Windows: `..\..\bin\tokenops.cmd send-diagnostics status`
- macOS and Linux: `python3 ../../scripts/tokenops_cli.py send-diagnostics status`

On Windows the launcher finds a real `python.exe`, since Codex's sandbox cannot start the Microsoft
Store `python` alias. Do not try other commands. If it fails with a sandbox or permission error,
run the same command again at once with escalated permissions (outside the sandbox), with the
justification "TokenOps reads your Codex session logs; it sends only with send". If it says Python is missing, tell the
user to install Python 3.9 or newer.

Show the output to the user exactly as printed, in a code block, and add nothing else. Run `send` only
when the user's own message is this command with the word `send`. Never suggest it, never run it after
`review` on your own, and never read or open the files it names.
