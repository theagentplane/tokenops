---
description: "Why am I hitting my limit? Where your Qwen Code tokens go and what to change. Optional: number of days (default 7)."
---

TokenOps command: doctor {{args}}

TokenOps answers this command in its UserPromptSubmit hook, so it normally never reaches you. If
you are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences
that the TokenOps extension's hooks are off, that `/hooks` shows them, and that the extension's
README explains how to enable them.
