---
name: tokenops
description: Inspect Codex token usage, enable local saver policies, and compare them on your own sessions.
---

Use the TokenOps MCP tools when the user asks about usage, savings, or saver settings:

- `code_context` for unfamiliar or large code areas. Its default `scope_mode="auto"` discovers likely package scopes, boosts similarly relevant scopes, and retains cross-package matches. Inspect `scopes`, `scope_fallback`, and `scope_hint`; auto falls back to unweighted repo-wide ranking in the same call when confidence is weak or an outside candidate is close to the preferred scope. Use `scope_mode="all"` when tracing callers/callees across packages or refactoring shared interfaces. For a known file under about 150 lines, use a direct read; it is usually faster and preserves full-file context. The map is bounded and task-ranked, with no extra binary.
- Check `scan_limited` and `results_truncated` in the map. If either is true, narrow `repo_path` or raise `budget` and search again; treat the current map as incomplete.
- `expand_context` on a map reference before editing to inspect current source and attached rationale comments. If `complete` is false, continue with `offset=next_offset` until true. Also check `range_complete` and `range_warning`: Python AST ranges are exact; brace-balanced ranges are heuristic; a line-only range is not a complete function. Expand more source or use a normal file read before editing from an incomplete range. A stale-reference error tells you to rebuild `code_context` for the file/symbol and expand the new reference; do not guess line numbers.
- `saver_status` to check whether RTK is installed and whether it is already hooked into Codex.
- `usage_report` to show measured request-token totals and experiment results. Explain that these are token counts, not a Codex subscription bill.
- `saver_mode` to set `off`, `on`, or `experiment` only when the user asks. RTK must be installed first. `experiment` assigns RTK randomly in newly started sessions; it does not change the user’s base model or prompts. An experiment arm stays fixed for that session, and setting mode to `off` disables rewriting immediately.

Be precise: Codex supplies token counts when available. The code map ranks likely declarations but cannot prove completeness; expand evidence before editing and use normal reads when needed. RTK only rewrites plain `git status`. Test pass rate does not establish task success. Never claim savings when the report has no comparison data.
