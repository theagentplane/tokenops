---
description: Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard)
argument-hint: "[start 7d | stop | review | send | discard]"
allowed-tools: Bash(tokenops send-diagnostics:*)
disable-model-invocation: true
---

!`tokenops send-diagnostics $ARGUMENTS`

Show the TokenOps output above to the user exactly as printed, inside a code block. Do not add anything
else and do not run any command: only the user sends diagnostics, by typing the command with `send`.
