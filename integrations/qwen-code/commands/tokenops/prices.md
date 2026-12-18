---
description: "How old TokenOps' prices are, and refresh them (status | refresh | auto on | auto off)."
---

TokenOps command: prices {{args}}

TokenOps answers this command in its UserPromptSubmit hook, so it normally never reaches you. If
you are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences
that the TokenOps extension's hooks are off, that `/hooks` shows them, and that the extension's
README explains how to enable them.
