# TokenOps for Codex

TokenOps gives Codex a local usage receipt and an opt-in saver policy. It stores aggregate
token counts, prompt counts, test outcomes, and adapter decisions under the plugin's data
directory. It does **not** copy prompts, tool output, or Codex's transcript, and it makes no
network requests.

The product goal is lower cost and elapsed time **per successfully completed task**, not terse
agent output. The main interaction is semantic zoom: Codex gets a small task-ranked map of likely
symbols, then expands only a cited source range when it needs evidence. A map can point to
`auth.py:validate_token`; expansion returns the current function body and its hash so Codex can
check the signature and side effects before editing.

## Install

From a local TokenOps checkout, add the repo marketplace and install its Codex plugin:

```text
codex plugin marketplace add .
codex plugin add tokenops@tokenops-codex
```

To install directly from GitHub, use
`codex plugin marketplace add https://github.com/theagentplane/tokenops.git --sparse .agents/plugins --sparse integrations/codex`
instead of the local marketplace command. Both paths are needed: the marketplace catalog and
the plugin package live in separate folders.

Restart Codex, then review and trust the plugin hooks in `/hooks` (CLI) or Settings > Hooks
(desktop). The integration requires Python 3.10+ and works on Windows, macOS, and Linux.

## Use

Ask Codex to use the TokenOps skill, or call its tools directly:

- `code_context` builds a task-ranked code map for Python, JavaScript/TypeScript, Go, Rust, Java,
  Ruby, PHP, C#, and C/C++. It is built in, local, and read-only. Its default `scope_mode="auto"`
  discovers package roots from common language manifests (with a path-based fallback), ranks them
  by confidence, gives similarly relevant scopes priority, and retains matches from other
  packages. If confidence is weak or an outside candidate is close to the best preferred-scope
  match, auto disables the boost and ranks repo-wide in the same call. The response lists ranked
  scopes, marks cross-package symbols, and explains strong matches omitted by the output budget.
  Use `scope_mode="all"` to rank every package equally, especially when tracing callers/callees or
  shared interfaces.
- `expand_context` expands one map reference into exact current source. Python symbols include
  their AST range plus bounded import, module-constant, and enclosing-class anchors; other
  supported brace languages use balanced-brace ranges and attached rationale comments. Check
  `range_quality`, `range_complete`, and `range_warning`: brace ranges are heuristic, and syntax
  that cannot be safely delimited falls back to a declaration line. Large ranges page in slices.
  Python body terms
  contribute weakly to ranking so conceptual queries can match descriptions inside functions;
  this remains lexical retrieval, not semantic search.
- `usage_report` — aggregate token usage and experiment results for the last 30 days (change
  the window with `days`). Codex token usage is reported as tokens, not as a subscription bill.
- `saver_status` — show saver mode and RTK availability.
- `saver_mode` — set `off`, `on`, or `experiment`.

`off` is the default. `on` delegates plain `git status` commands to an installed RTK binary.
`experiment` requires RTK and randomly assigns newly started sessions to RTK on or off; each
session keeps its assignment through resume and compaction. It compares tokens per prompt
plus test pass rate from recognizable output; unknown test outcomes are excluded. The experiment
is informational; a test pass rate is not proof that the task was completed correctly. Setting
saver mode to `off` disables rewriting immediately.

Use semantic zoom for unfamiliar or large areas. If you already know the target file and it has
fewer than about 150 lines, a direct read is usually faster and retains all its surrounding
context. The threshold is a practical heuristic, not a measured crossover point.

The code lens stays local and read-only: it follows no symlinked files or directories, confines
paths to the current workspace, scans at most 2,000 files / 25 MB, skips files over 256 KB, and
returns at most 40 ranked symbols. Expansions default to 80 lines (the maximum) and 20 KB per
call. Each map reference carries a source hash; if the file changes, expansion names the content
hash mismatch and directs Codex to rebuild the map for that symbol instead of guessing line
numbers or reading the whole file. Check `scan_limited` and `results_truncated`; if either is true,
narrow `repo_path` or raise `budget` and search again. The token budget is approximate (four
characters per token), not a model tokenizer. Normal Codex reads remain available when they are
the better tool.

### Example trace from this checkout

Reproduce the side-by-side terminal trace from the repository root:

```text
python integrations/codex/scripts/demo_semantic_zoom.py
```

Run the 20-task local retrieval pilot with:

```text
python integrations/codex/scripts/benchmark_semantic_zoom.py
```

The 20 checked-in tasks are the development set. Run the separate 15-case structural stress check
with:

```text
python integrations/codex/scripts/benchmark_scope_generalization.py
```

That held-out check uses generated flat-package and 30-sibling-package fixtures to exercise the
scope fallback; it is not a benchmark on an independent production repository.

It compares a direct read of the annotated target file with the actual MCP map-and-expand loop,
reporting exact response characters, top-1/top-5 target retrieval, tool calls, and local retrieval
time. The tasks are drawn from this repository. It does not call a model or measure billed tokens,
agent latency, or task completion; use it to find ranking regressions, not as a savings claim.

Current pilot (20 manually labeled tasks) compares scope-aware `auto`, unrestricted `all`, and
`auto` with `repo_path="integrations/codex"`. It reports both symbol recall and whether the target
package appears among the top-ranked scopes. This is an early retrieval diagnostic, not evidence
that the feature saves end-to-end cost; map-and-expand uses two MCP calls, and measured local
retrieval time excludes model inference and agent round-trip latency. Run the benchmark for current
numbers. Use `scope_mode="all"` when the task likely crosses package boundaries, and narrow
`repo_path` when the task clearly belongs to a known package.

Task: Find where model request token usage is aggregated. `code_context` ran against the full
TokenOps repository (scan limit not reached) with an 800-token budget. It selected
`integrations/codex/scripts/tokenops_codex/usage.py:model_request` and returned a 28-line complete
Python symbol from the default 80-line `expand_context` page. The baseline file has 183 lines.
The repo-wide map was budget-truncated (`results_truncated=true`); its 3,202-character response
plus the 2,175-character expansion (including bounded Python anchors) totalled 5,377 characters,
versus 7,311 for the whole file (26.5% fewer characters in this one trace). The map estimated 798
tokens. This is a reproducible interaction demo, not evidence that arbitrary tasks preserve
quality or reduce billed tokens; those claims need repeated task-level outcome benchmarks.

The RTK adapter only rewrites plain `git status` commands to the corresponding RTK wrapper. This
narrow boundary matters because Codex requires rewritten tool input to carry an allow decision.
It avoids rewriting if RTK's Codex hook is already configured. If RTK is absent, returns an
unexpected command, or errors, Codex runs the original command.

## What is saved

The plugin data directory contains one small JSON aggregate per session and a settings file.
Stored fields include session ID, timestamps, model names, numeric usage fields, request and
prompt counts, RTK assignment and rewrite counts, and coarse test outcomes. It does not store
prompt text or transcript content. Remove the plugin's data directory to erase these local
aggregates.

Codex owns and saves its conversation transcript. TokenOps only stores the aggregate receipt;
it does not create a second transcript or a searchable transcript vault.

## Development

Run the integration's tests with:

```text
python -m pytest integrations/codex/tests
```

The MCP server uses only the Python standard library. Codex desktop plugin hooks must be
reviewed and trusted; hooks are not part of the public plugin directory distribution path.
