# 30. List the skills you never use by name only

- Status: Proposed
- Date: 2026-12-25
- Deciders: maintainers

## Context

Claude Code sends the name and description of every listed skill with every call. The doctor already
names skills that are never used (ADR 0027), but the user has to act on each. In one user's 30 days of
logs, 53 of 60 listed skills were never used. The 45 this saver reaches cost about 3% of spend. On 95 short
SWE-bench runs the skill list was 16% of spend. The same logs argued against two other ideas: trimming
shell output (no gain once the agent fetches the cut text again) and skipping duplicate results (0.01%).

## Decision

A `skills` saver in the Claude Code plugin, off by default. It sets unused skills to `"name-only"` in
the documented `skillOverrides` setting of `~/.claude/settings.json`.

- **Unused:** not run by the user or Claude in 30 days in any project on the machine, subagents
  included, and listed for 14 or more. The setting is global, so a use anywhere counts.
- **Not a project's own skills:** in a project opened rarely they look unused, and they cost 0.1% of
  spend in the same logs.
- **Name only, not off:** the skill stays usable, so a wrong guess costs little.
- **It corrects itself:** a skill that is used gets its description back at the next session start.
- It works like the `mcp` saver (ADR 0028): a daily background scan, a change at a session's start
  with a notice, a dry run, `restore`, and 14 days alone after the user changes something back. It never
  changes an entry the user made.

## Alternatives

- `"off"` or `"user-invocable-only"`: rejected. Little more is saved, and Claude can no longer run the
  skill.
- `skillListingMaxDescChars`: rejected as the default. It also shortens the skills in use.
- `disableBundledSkills`: rejected. It removes all of them.

## Consequences

- Claude may pick a shortened skill less often by itself, because it sees only the name.
- `skillOverrides` reaches bundled, user, project and account (`anthropic-skills:`) skills, checked in
  Claude Code 2.1.351 and 2.1.358. It does not reach skills of marketplace plugins; the dry run lists them instead.
- Only Claude Code has such a setting among the supported agents; the others report the saver as n/a.
