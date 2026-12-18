---
name: saver
description: Saver mode: make your Antigravity quota last longer (on | off | status | cap <$> [day|session] | set <saver> on|off|ab).
disable-model-invocation: true
---

Usage: `/tokenops:saver on|off|status`, `/tokenops:saver cap <dollars> [day|session]`, `/tokenops:saver cap off`, `/tokenops:saver set <saver> on|off|ab`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences that
the TokenOps plugin's hooks did not run: if the plugin was installed during this session, restart agy;
otherwise `agy plugin list` shows whether the plugin is enabled.
