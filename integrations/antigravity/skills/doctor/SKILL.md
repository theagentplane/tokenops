---
name: doctor
description: Why am I hitting my limit? Where your Antigravity tokens go and what to change. Optional: number of days (default 7).
disable-model-invocation: true
---

Usage: `/tokenops:doctor [days]`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not run. Do not run any tools. Tell the user in two sentences that
the TokenOps plugin's hooks did not run: if the plugin was installed during this session, restart agy;
otherwise `agy plugin list` shows whether the plugin is enabled.
