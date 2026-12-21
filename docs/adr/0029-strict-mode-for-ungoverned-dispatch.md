# 0029. Fail-closed strict mode rejects ungoverned provider dispatch

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-21 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

`tokenops.providers.complete` and `tokenops.providers.stream_complete` are public callables.
Governance only runs when model calls pass through `wrap_complete`, `wrap_stream`, or a
Chronicle `wrap_llm` boundary. In practice, callers can accidentally forget to inject the
governed callable—as the native example agents previously allowed via
`do_complete = complete_fn or complete`—causing model calls to execute with no budget check,
no spend recorded, and no halt.

## Options considered

### Option A: Opt-in `strict=True` on `tokenops_run` plus explicit `complete_fn` in examples

Add `strict: bool = False` to `tokenops_run`. When active, contextvars track whether execution
is inside a governed dispatch wrapper (`wrap_complete`, `wrap_stream`, or Chronicle `wrap_llm`
via the crossing hook). Calling raw `complete` or `stream_complete` directly raises
`UngovernedDispatchError` (eagerly, before streaming iteration). Native example agents raise
`ValueError` when `complete_fn` is `None`.

- Good: Backwards-compatible default; preserves explicit standalone usage; catches accidental
  bypasses immediately, including across `asyncio.to_thread`; no new dependencies or I/O.
- Bad: Does not catch callers that bypass `tokenops.providers` and call vendor SDKs directly.
  Callers must opt in to `strict=True`.

### Option B: Default `strict=True` globally inside `tokenops_run`

- Good: Catches accidental bypasses without opting in.
- Bad: Breaking change for any existing caller invoking `tokenops.providers.complete` directly
  inside a `tokenops_run` scope during local development or testing.

### Option C: Make `tokenops.providers.complete` private

- Good: Makes accidental import slightly less likely.
- Bad: Breaks existing public imports (servers, adapters, tests) without actually preventing
  bypass if a caller still reaches the helper.

## Decision

We will adopt Option A: add opt-in `strict: bool = False` to `tokenops_run`, raise
`UngovernedDispatchError` on ungoverned calls to `tokenops.providers.complete` and
`tokenops.providers.stream_complete` when strict mode is active, keep nested default scopes
from weakening an outer `strict=True` run, and remove silent raw fallbacks from the native
example agents.

## Consequences

- **Good:** Runs that opt in to `strict=True` fail closed instead of silently skipping
  governance. Example agents fail fast when callers forget `complete_fn`.
- **Bad or risky:** Direct third-party SDK calls that skip `tokenops.providers` remain outside
  in-process enforcement (documented in `SECURITY.md`). Callers must opt in to `strict=True`.
- **Follow-ups:** Consider whether a future major version should default `strict=True`, and
  whether LangChain example agents under `examples/brief/` should follow the same explicit
  injection pattern.

## Impact on other repositories

None. Local to `tokenops`.

## Links

- Issue [#109](https://github.com/theagentplane/tokenops/issues/109)
- [SECURITY.md](../../SECURITY.md)
