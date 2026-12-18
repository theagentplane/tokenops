# 0021. Each saver is on, off or A/B tested, as the user sets; a command shows what each saved or cost

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

Saver mode was one switch. With it on, RTK and caveman ran in a random half of sessions and TokenOps
turned one off by itself once it had measured no saving (ADR 0010). The other savers had no setting of
their own and no measurement. Users want to choose each saver, see what each one saved or cost, and
decide for themselves.

While adding this we found that in Claude Code and Codex the command and the hooks kept settings in
different folders, because only hooks are given `$CLAUDE_PLUGIN_DATA` / `$PLUGIN_DATA`.

## Options considered

### Option A: a setting per saver, and an evaluation the user runs

- Good: the user stays in control; every saver can be measured the same way.
- Bad: nothing is measured until the user asks for it.

### Option B: one A/B for saver mode as a whole

- Good: one number, and half as much waiting.
- Bad: it cannot say which saver to turn off.

### Option C: keep turning savers off automatically

- Good: no work for the user.
- Bad: settings change behind the user's back, on a measure that cannot see the quality of the work.

## Decision

We will take Option A. It replaces the saver A/B in ADR 0010.

- `config.json` holds `"savers": {"<name>": "on" | "off" | "ab"}`; `saver set` writes the same file. A
  file that is not valid JSON is reported, never overwritten.
- The default is on, except caveman and prune, which are off. No saver is A/B tested by default.
- `ab` draws a half once per session, per saver. The spend cap cannot be `ab`: a limit the user set is
  never skipped at random.
- `saver-eval` compares usage per prompt between the halves with a 95% range. It only names a saver as
  costing extra with 10 or more sessions on each side and the whole range above zero. Tokens cut from
  tool results are shown next to it, not added in. The user turns savers off.
- Settings live in `~/.tokenops/<agent>`, which commands and hooks both reach. Antigravity keeps
  `$PLUGIN_DATA`, since its hooks also answer its commands.

## Consequences

- **Good:** a saver that costs extra can be found and turned off, per user, on their own work.
- **Bad or risky:** an A/B takes at least 20 sessions, and more to see a small effect. Usage cannot show
  whether the work went as well. Testing many savers at once makes it likelier that one looks costly by
  chance.
- **Follow-ups:** none.

## Impact on other repositories

None.

## Links

ADR 0010, ADR 0013, ADR 0017; `tests/agent_live`, which sets a saver from inside each real agent and
checks that the hooks obey.
