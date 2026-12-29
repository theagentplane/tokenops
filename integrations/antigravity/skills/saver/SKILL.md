---
name: saver
description: Saver mode: make your Antigravity quota last longer (on | off | status | cap <$> [session|day|week] | cap +<$> | set <saver> on|off|ab | mcp [restore <name>|all]).
disable-model-invocation: true
---

Usage: `/tokenops:saver on|off|status`, `/tokenops:saver cap <dollars> [session|day|week|<N>h] [now] [project] [model <name>]`, `/tokenops:saver cap +<dollars>`, `/tokenops:saver cap off [number]`, `/tokenops:saver set <saver> on|off|ab`, `/tokenops:saver mcp` (what the `mcp` saver switched off and would switch off), `/tokenops:saver mcp restore <name>|all`

TokenOps answers this command in its PreInvocation hook, so it normally never reaches you. If you
are reading it, the hook did not answer it. Do not run any tools. Tell the user in two sentences
that TokenOps did not answer: restart Antigravity (or agy) if the plugin was installed or updated
since it started, and update the plugin if it is older than 0.6.0; otherwise check that the
TokenOps plugin is enabled (`agy plugin list`, or the App's Plugins page).
