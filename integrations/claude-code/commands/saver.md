---
description: Saver mode - make your Claude limit last longer, like Low Power Mode (on | off | status | cap <$> [day|session] | policy <name> on|off)
argument-hint: "[on | off | status | cap 5 day | cap off | policy <name> on|off]"
allowed-tools: Bash(tokenops:*)
---

!`tokenops saver ${ARGUMENTS:-status}`

Show the TokenOps output above to the user exactly as printed. Do not add anything else.
