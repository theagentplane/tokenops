---
description: Saver mode - make your Claude limit last longer, like Low Power Mode (on | off | status | set <saver> on|off|ab | cap <$> [day|session] | trim <tokens> | mcp-off [days] [apply <name>|all] | mcp-on [all])
argument-hint: "[on | off | status | cap 5 day | cap off | trim 4000 | set rtk off | mcp-off | mcp-on all]"
allowed-tools: Bash(tokenops:*)
---

!`tokenops saver $ARGUMENTS`

Show the TokenOps output above to the user exactly as printed. Do not add anything else.
