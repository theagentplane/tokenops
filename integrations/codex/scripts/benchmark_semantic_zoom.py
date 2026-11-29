"""Small, repeatable A/B pilot for semantic code retrieval on this repository.

This measures retrieval, response characters, local tool time, and MCP round trips.
It does not call a model or claim task success, billed-token savings, or end-to-end latency.
"""

from __future__ import annotations

import json
import argparse
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from tokenops_codex import code_context  # noqa: E402
from tokenops_mcp import handle  # noqa: E402

REPO = SCRIPT_DIR.parents[2]
BUDGET = 800

# Queries are written before evaluation and map to manually annotated source symbols.
TASKS = [
    ("usage-request", "aggregate per-model input and output tokens from a Codex model request", "integrations/codex/scripts/tokenops_codex/usage.py", "model_request"),
    ("usage-prompt", "count submitted prompts and update the session record", "integrations/codex/scripts/tokenops_codex/usage.py", "prompt"),
    ("tool-outcome", "record shell tool results and recognize test pass or failure", "integrations/codex/scripts/tokenops_codex/usage.py", "tool_result"),
    ("usage-report", "compare randomized saver experiment arms and report tokens per prompt", "integrations/codex/scripts/tokenops_codex/usage.py", "report"),
    ("token-total", "sum input output and cached token categories for one session", "integrations/codex/scripts/tokenops_codex/usage.py", "_tokens"),
    ("path-boundary", "ensure repository paths cannot escape the current workspace", "integrations/codex/scripts/tokenops_codex/code_context.py", "_root"),
    ("repo-scan", "walk source files while enforcing size limits and skipping symlinks", "integrations/codex/scripts/tokenops_codex/code_context.py", "_files"),
    ("python-symbols", "extract Python AST function and class ranges with signatures", "integrations/codex/scripts/tokenops_codex/code_context.py", "_symbols"),
    ("task-ranking", "rank declarations for a natural language task within a token budget", "integrations/codex/scripts/tokenops_codex/code_context.py", "extract"),
    ("source-reference", "encode exact source lines and a content hash into a reference", "integrations/codex/scripts/tokenops_codex/code_context.py", "_ref"),
    ("stale-reference", "reject changed files and explain how to rebuild a source map", "integrations/codex/scripts/tokenops_codex/code_context.py", "expand"),
    ("anchor-context", "include bounded module imports constants and enclosing class context", "integrations/codex/scripts/tokenops_codex/code_context.py", "_python_anchors"),
    ("mode-storage", "persist a validated saver mode setting", "integrations/codex/scripts/tokenops_codex/store.py", "set_mode"),
    ("recover-json", "read plugin state and recover safely from missing or invalid json", "integrations/codex/scripts/tokenops_codex/store.py", "_read"),
    ("rtk-safety", "rewrite only a plain read-only git status command through RTK", "integrations/codex/scripts/tokenops_codex/rtk.py", "rewrite"),
    ("rtk-binary", "find an installed RTK executable without requiring it", "integrations/codex/scripts/tokenops_codex/rtk.py", "binary"),
    ("duplicate-hook", "avoid rewriting when the RTK hook is already configured", "integrations/codex/scripts/tokenops_codex/rtk.py", "status"),
    ("experiment-arm", "keep a session assigned to its randomized RTK or baseline arm", "integrations/codex/scripts/tokenops_codex/rtk.py", "should_run"),
    ("mcp-dispatch", "dispatch JSON RPC tool calls to code mapping and source expansion", "integrations/codex/scripts/tokenops_mcp.py", "_call"),
    ("mcp-init", "respond to MCP initialization with protocol and server information", "integrations/codex/scripts/tokenops_mcp.py", "handle"),
]


def _call(name: str, arguments: dict[str, Any], request_id: int) -> str:
    response = handle(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    if response is None or response.get("result", {}).get("isError"):
        detail = response or {}
        raise RuntimeError(f"{name} failed: {detail}")
    return response["result"]["content"][0]["text"]


def _run_scope(scope_name: str, repo_path: str, scope_mode: str = "auto") -> list[dict[str, Any]]:
    previous = Path.cwd()
    os.chdir(REPO)
    rows = []
    try:
        scope_root = (REPO / repo_path).resolve()
        _, _, package_roots = code_context._files(scope_root)
        for case_id, query, target_path, target_symbol in TASKS:
            started = time.perf_counter()
            baseline_source = (REPO / target_path).read_text(encoding="utf-8")
            baseline_ms = (time.perf_counter() - started) * 1000

            started = time.perf_counter()
            map_target_path = (
                target_path
                if repo_path == "."
                else Path(target_path).relative_to(repo_path).as_posix()
            )
            map_text = _call(
                "code_context",
                {
                    "query": query,
                    "repo_path": repo_path,
                    "budget": BUDGET,
                    "scope_mode": scope_mode,
                },
                1,
            )
            context_map = json.loads(map_text)
            entries = context_map["symbols"]
            target_scope = code_context._package_scope(map_target_path, package_roots)
            selected = entries[0] if entries else None
            expand_text = ""
            if selected:
                expand_text = _call(
                    "expand_context",
                    {"ref_id": selected["ref_id"], "repo_path": repo_path},
                    2,
                )
            zoom_ms = (time.perf_counter() - started) * 1000
            selected_target = bool(
                selected
                and selected["path"] == map_target_path
                and selected["name"] == target_symbol
            )
            top_five_target = any(
                item["path"] == map_target_path and item["name"] == target_symbol
                for item in entries[:5]
            )
            zoom_chars = len(map_text) + len(expand_text)
            rows.append(
                {
                    "scope": scope_name,
                    "scope_mode": scope_mode,
                    "case": case_id,
                    "target": f"{target_path}:{target_symbol}",
                    "baseline_chars": len(baseline_source),
                    "zoom_chars": zoom_chars,
                    "character_reduction_pct": round(
                        100 * (len(baseline_source) - zoom_chars) / max(1, len(baseline_source)),
                        1,
                    ),
                    "top1": selected_target,
                    "top5": top_five_target,
                    "target_scope": target_scope,
                    "scope_top1": bool(
                        context_map.get("scopes")
                        and context_map["scopes"][0]["path"] == target_scope
                    ),
                    "scope_top5": any(
                        item["path"] == target_scope
                        for item in context_map.get("scopes", [])[:5]
                    ),
                    "selected": (
                        f"{selected['path']}:{selected['name']}" if selected else None
                    ),
                    "tool_calls": 2 if selected else 1,
                    "baseline_local_ms": round(baseline_ms, 3),
                    "zoom_local_ms": round(zoom_ms, 3),
                }
            )
    finally:
        os.chdir(previous)
    return rows


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    reductions = [row["character_reduction_pct"] for row in rows]
    return {
        "cases": len(rows),
        "summary": {
            "top1_recall": round(sum(row["top1"] for row in rows) / len(rows), 3),
            "top5_recall": round(sum(row["top5"] for row in rows) / len(rows), 3),
            "scope_top1_recall": round(
                sum(row["scope_top1"] for row in rows) / len(rows), 3
            ),
            "scope_top5_recall": round(
                sum(row["scope_top5"] for row in rows) / len(rows), 3
            ),
            "median_character_reduction_pct": round(statistics.median(reductions), 1),
            "cases_with_fewer_response_chars": sum(
                row["character_reduction_pct"] > 0 for row in rows
            ),
            "baseline_tool_calls": len(rows),
            "zoom_tool_calls": sum(row["tool_calls"] for row in rows),
            "median_baseline_local_ms": round(
                statistics.median(row["baseline_local_ms"] for row in rows), 3
            ),
            "median_zoom_local_ms": round(
                statistics.median(row["zoom_local_ms"] for row in rows), 3
            ),
        },
        "results": rows,
    }


def run() -> dict[str, Any]:
    scopes = {
        "repository-auto": (".", "auto"),
        "repository-all": (".", "all"),
        "codex-integration-auto": ("integrations/codex", "auto"),
    }
    return {
        "benchmark": "semantic-zoom-local-pilot",
        "budget_tokens": BUDGET,
        "tool_call_policy": "one direct file read vs code_context plus top-ranked expand_context",
        "measurement": "serialized MCP response characters; local tool time excludes model inference",
        "limitations": [
            "single repository and manually annotated symbols",
            "top-ranked symbol is a retrieval proxy, not task completion",
            "no model calls, billed tokens, tool-schema overhead, or agent round-trip latency",
        ],
        "scopes": {
            name: _summarize(_run_scope(name, repo_path, scope_mode))
            for name, (repo_path, scope_mode) in scopes.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="include every per-task benchmark row"
    )
    args = parser.parse_args()
    result = run()
    if not args.full:
        result = {key: value for key, value in result.items() if key != "scopes"} | {
            "scopes": {
                name: {key: value for key, value in scope.items() if key != "results"}
                for name, scope in result["scopes"].items()
            }
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
