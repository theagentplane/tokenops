---
description: "Saver mode: make your limit last longer (on | off | status | set <saver> on|off|ab | cap <$> [session|day|week] | cap +<$> | trim | mcp [restore <name>|all])."
---

TokenOps command: saver {{args}}

TokenOps answers this command in its UserPromptSubmit hook, so it normally never reaches you. If
you are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences
that the TokenOps extension's hooks are off, that `/hooks` shows them, and that the extension's
README explains how to enable them.
