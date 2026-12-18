---
description: What each TokenOps saver saved or cost you, and which to turn off (you decide)
allowed-tools: Bash(tokenops saver-eval:*)
disable-model-invocation: true
---

!`tokenops saver-eval`

Show the TokenOps output above to the user exactly as printed, inside a code block. Do not add or
recompute numbers. If it names savers that cost extra, ask the user whether to turn them off, and
stop there. Only after the user says yes, run `tokenops saver set <those savers> off` and show its
output. If it names none, do not suggest turning anything off.
