---
name: tokenops-prices
description: How old TokenOps' model prices are, and refresh them. Run when the user types $tokenops-prices with status, refresh, auto on or auto off.
---

Run this command from this skill's folder (the folder that holds this SKILL.md), with what the
user asked (`status`, `refresh`, `auto on` or `auto off`; default `status`):

```
python ../../scripts/tokenops_cli.py prices status
```

If `python` fails, try `python3`, then `py -3`. On Windows, Codex's sandbox cannot start the
Microsoft Store `python` alias ("The file cannot be accessed by the system"): run `where.exe
python` and use the first `python.exe` that is not under `WindowsApps`, or ask to run the
command outside the sandbox. Show the output to the user exactly as
printed. Do not add anything else.
