---
name: doctor
description: Why am I hitting my limit? Where your Antigravity tokens go and what to change. Optional: number of days (default 7).
disable-model-invocation: true
---

Usage: `/tokenops:doctor [days]`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not answer it. Do not run any tools. Tell the user in two sentences
that TokenOps did not answer: restart Antigravity (or agy) if the plugin was installed or updated
since it started, and update the plugin if it is older than 0.6.0; otherwise check that the
TokenOps plugin is enabled (`agy plugin list`, or the App's Plugins page).
