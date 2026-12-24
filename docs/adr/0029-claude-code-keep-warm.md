# 29. Keep the Claude Code prompt cache warm with a background hook

- Status: Proposed
- Date: 2026-12-23
- Deciders: maintainers

## Context

After an hour idle, the next message writes the whole conversation to the cache again, at 2x the
input price, while a cache read costs a small fraction of it. The resume guard warns after the fact.
The maintainer asked for a saver that keeps the cache alive, using Claude Code hooks only.

## Decision

A `keepwarm` saver, off by default because its pings spend usage, and switched on with
`saver set keepwarm on`. While it is off and saver mode is on, a session start mentions it at most
once in 14 days. A `Stop` hook with `asyncRewake` waits 50 minutes, then wakes Claude for
a one-word turn. The ping count comes from the user's own past breaks. It never pings an expired
cache.

## Alternatives

- A separate opt-in command: rejected, so that savers keep one set of switches.
- A local proxy that replays the last request: rejected. It sits between the user and the provider
  and handles their credentials; hooks were requested instead.

## Consequences

- Each ping adds a short turn to the conversation and uses plan usage or API credit.
- It needs the session open and the machine awake, and depends on `asyncRewake` behaviour.
- Whether automated pings count as ordinary subscription use has not been confirmed with Anthropic.
- When it is offline it waits, so it opens a connection to the API host Claude Code uses, and sends
  nothing. A failed ping is retried from a `StopFailure` hook; Claude Code 2.1.358 wakes on that hook's
  exit code although its docs say the event ignores it.
