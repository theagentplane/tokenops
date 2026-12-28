---
description: Saver mode - make your Claude limit last longer, like Low Power Mode (on | off | status | set <saver> on|off|ab | cap <$> [session|day|week|<N>h] [now] [project] [model <name>] | cap +<$> | trim <tokens> | mcp [restore <name>|all] | skills [restore <name>|all])
argument-hint: "[on | off | status | cap 5 day | cap +5 | cap off | trim 4000 | set rtk off | set mcp on | mcp | mcp restore all | set skills on | skills]"
allowed-tools: Bash(tokenops:*)
---

!`tokenops saver $ARGUMENTS`

Show the TokenOps output above to the user exactly as printed. Do not add anything else.
