# 0032. TokenOps for Cursor adds its hooks to the user's own hooks file

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-29 |
| Deciders | Susheem Koul |

## Context

TokenOps for Cursor (ADR 0024) ships its hooks inside the plugin. Cursor's new app (the Agents window)
runs local chats in a background process, the agent host. That process reads hooks from
`~/.cursor/hooks.json`, the project's `.cursor/hooks.json`, team and enterprise files, and Claude Code's
settings files. It never reads a plugin's hooks, though the app still loads the plugin's skills. Checked
in the shipped code of 3.35.11 and 3.36.19 on Windows. So there TokenOps recorded no usage, no saver or
spend cap acted, and `saver status` still said saver mode was on. The classic editor runs both kinds.

## Options considered

### Option A: add our hooks to `~/.cursor/hooks.json`

- Good: works in both of Cursor's apps, for every project, with the same handlers.
- Bad: edits a file the user owns; the entries stay behind if the plugin is deleted by hand.

### Option B: wait for Cursor to run plugin hooks

- Good: nothing to change here.
- Bad: no date, and until then the plugin silently does nothing.

### Option C: read usage from the agent host's own files

- Good: no hooks for usage.
- Bad: an undocumented database, and it cannot hold a message, so no resume guard or spend cap.

## Decision

We will ship Option A. `tokenops hooks install` adds the entries, `hooks remove` takes them out, and
turning saver mode on or changing a saver adds them as well and says so. Other entries are kept, and a
file that is not plain JSON is never changed. Our entries end in the word `user`; the plugin's own hooks
stay for the classic editor and do nothing for an event the user's file covers, so nothing counts twice.
The doctor and `saver status` warn when the entries are missing, or when the newest chat left no record.

## Consequences

- **Good:** usage, savers and caps work in the new app, and a silent failure is now visible.
- **Bad or risky:** one more install step for people who only use the doctor. The check for a silent
  chat reads `~/.grok/agent-host-daemon`, which is not documented; if it changes, only that warning stops.
- **Follow-ups:** drop the entries once Cursor runs plugin hooks in the new app.

## Impact on other repositories

None.

## Links

ADR 0024, 0031. KAN-180.
