---
name: send-diagnostics
description: Help TokenOps find out why a policy cost more - see exactly what would be sent, then decide (start 7d | review | send | discard)
disable-model-invocation: true
---

Usage: `/tokenops:send-diagnostics start 7d`, `stop`, `review`, `send`, `discard`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences that
the TokenOps plugin's hooks did not run: if the plugin was installed during this session, restart agy;
otherwise `agy plugin list` shows whether the plugin is enabled.
