---
name: tokenops-saver
description: TokenOps saver mode for Codex, like Low Power Mode for your limit. Run when the user types $tokenops-saver with on, off or status, or asks to turn TokenOps saver mode on or off.
---

Run this command from this skill's folder (the folder that holds this SKILL.md), with `on`,
`off` or `status` as the user asked (default `status`):

```
python ../../scripts/tokenops_cli.py saver status
```

If `python` fails, try `python3`, then `py -3`. On Windows, Codex's sandbox cannot start the
Microsoft Store `python` alias ("The file cannot be accessed by the system"): run `where.exe
python` and use the first `python.exe` that is not under `WindowsApps`, or ask to run the
command outside the sandbox. Show the output to the user exactly as
printed. Do not add anything else.
