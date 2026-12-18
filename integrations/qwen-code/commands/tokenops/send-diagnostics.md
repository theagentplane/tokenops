---
description: "Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard)"
---

TokenOps command: send-diagnostics {{args}}

TokenOps answers this command in its UserPromptSubmit hook, so it normally never reaches you. If
you are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences
that the TokenOps extension's hooks are off, that `/hooks` shows them, and that the extension's
README explains how to enable them.
