"""Show the Codex semantic-zoom loop beside a blind full-file read."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from tokenops_mcp import handle

ROOT = Path(__file__).resolve().parents[3]
TARGET = Path("integrations/codex/scripts/tokenops_codex/usage.py")
QUERY = "model request token usage aggregation"
MAP_BUDGET = 800


def _tool_call(name: str, arguments: dict[str, Any], request_id: int) -> str:
    response = handle(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    if response is None:
        raise RuntimeError(f"MCP tool {name} returned no response")
    result = response.get("result", {})
    if result.get("isError"):
        raise RuntimeError(result.get("content", [{}])[0].get("text", f"{name} failed"))
    return result["content"][0]["text"]


def capture(root: Path = ROOT) -> dict[str, Any]:
    """Run both sides through the same MCP handler and return measured text sizes."""
    previous = Path.cwd()
    os.chdir(root)
    try:
        map_text = _tool_call(
            "code_context",
            {"query": QUERY, "repo_path": ".", "budget": MAP_BUDGET},
            1,
        )
        code_map = json.loads(map_text)
        match = next(
            (
                item
                for item in code_map["symbols"]
                if item["path"] == TARGET.as_posix() and item["name"] == "model_request"
            ),
            None,
        )
        if match is None:
            raise RuntimeError(
                "The map did not return model_request; inspect scan_limited/results_truncated "
                "and adjust the query or budget."
            )
        expanded_text = _tool_call(
            "expand_context", {"ref_id": match["ref_id"], "repo_path": "."}, 2
        )
        expanded = json.loads(expanded_text)
        source = (root / TARGET).read_text(encoding="utf-8")
        return {
            "file": TARGET.as_posix(),
            "symbol": match["name"],
            "map_budget": code_map["budget"],
            "map_tokens": code_map["approx_context_tokens"],
            "scan_limited": code_map["scan_limited"],
            "results_truncated": code_map["results_truncated"],
            "map_chars": len(map_text),
            "expand_chars": len(expanded_text),
            "full_file_chars": len(source),
            "full_file_lines": len(source.splitlines()),
            "expanded_lines": expanded["end_line"] - expanded["start_line"] + 1,
            "complete": expanded["complete"],
            "source_preview": "\n".join(expanded["source"].splitlines()[:3]),
        }
    finally:
        os.chdir(previous)


def render(report: dict[str, Any]) -> str:
    """Render a compact terminal comparison with no color or terminal dependency."""
    semantic_chars = report["map_chars"] + report["expand_chars"]
    reduction = round((1 - semantic_chars / report["full_file_chars"]) * 100, 1)
    left_width, right_width = 40, 58
    top = f"+- {'BLIND FILE READ':<{left_width}} -+- {'SEMANTIC ZOOM':<{right_width}} -+"
    divider = f"+-{'-' * left_width}-+-{'-' * right_width}-+"
    bottom = f"+-{'-' * left_width}-+-{'-' * right_width}-+"

    def row(left: str, right: str) -> str:
        return f"| {left:<{left_width}} | {right:<{right_width}} |"

    lines = [
        "Semantic zoom for code: map first, exact evidence on demand.",
        top,
        row(
            f"{report['full_file_lines']} lines | {report['full_file_chars']:,} chars",
            f"Repo map | {report['map_budget']} token budget",
        ),
        row(
            "Read the whole file to find one function",
            f"Map response | {report['map_chars']:,} chars | ~{report['map_tokens']} tokens",
        ),
        row("", f"{Path(report['file']).name}:{report['symbol']}"),
        row("", f"Expand | {report['expanded_lines']} lines | complete={report['complete']}"),
        row("", f"Expansion response | {report['expand_chars']:,} chars"),
        divider,
        row(
            f"{report['full_file_chars']:,} chars enter context",
            f"{semantic_chars:,} chars | {reduction}% fewer characters",
        ),
        row(
            "",
            f"scan_limited={report['scan_limited']} | results_truncated={report['results_truncated']}",
        ),
        bottom,
        f"  {report['source_preview']}",
        "  Character counts compare tool text with raw source; they are not billed-token savings.",
    ]
    return "\n".join(lines)


def main() -> None:
    print(render(capture()))


if __name__ == "__main__":
    main()
