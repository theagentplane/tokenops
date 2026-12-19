---
name: send-diagnostics
description: Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard)
disable-model-invocation: true
---

Usage: `/tokenops:send-diagnostics start 7d`, `stop`, `review`, `send`, `discard`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not answer it. Do not run any tools. Tell the user in two sentences
that TokenOps did not answer: restart Antigravity (or agy) if the plugin was installed or updated
since it started, and update the plugin if it is older than 0.6.0; otherwise check that the
TokenOps plugin is enabled (`agy plugin list`, or the App's Plugins page).
