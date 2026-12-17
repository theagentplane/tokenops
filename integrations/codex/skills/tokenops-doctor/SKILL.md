---
name: tokenops-doctor
description: Why am I hitting my Codex limit? Run when the user asks where their Codex usage or tokens go, why they hit a limit, or types $tokenops-doctor (optionally with a number of days).
---

Run this command from this skill's folder (the folder that holds this SKILL.md), with the number
of days the user gave, or 7:

```
python ../../scripts/tokenops_cli.py doctor --days 7 --color never
```

If `python` fails, try `python3`, then `py -3`. On Windows, Codex's sandbox cannot start the
Microsoft Store `python` alias ("The file cannot be accessed by the system"): run `where.exe
python` and use the first `python.exe` that is not under `WindowsApps`, or ask to run the
command outside the sandbox. Show the output to the user exactly as
printed, inside a code block. Do not recompute numbers or promise savings it does not show. Then
say in one sentence which change to make first.
