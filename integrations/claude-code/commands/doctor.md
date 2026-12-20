---
description: Why am I hitting my limit? The prompts that cost the most, where your usage goes, and what to change
argument-hint: "[days] [--session last|ID] [--card]"
allowed-tools: Bash(tokenops:*)
---

!`tokenops doctor $ARGUMENTS --format markdown`

Show the TokenOps output above to the user exactly as printed. It is Markdown: do not put it in a code
block. Do not recompute numbers or promise savings it does not show, and add nothing after it:
it already says which change to make first.
