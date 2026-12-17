---
name: prices
description: Model prices TokenOps uses: status, refresh, or auto on | auto off.
disable-model-invocation: true
---

Usage: `/tokenops:prices status|refresh|auto on|auto off`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences that
the TokenOps plugin's hooks did not run: if the plugin was installed during this session, restart agy;
otherwise `agy plugin list` shows whether the plugin is enabled.
