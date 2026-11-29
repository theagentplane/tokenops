"""Tiny stdio MCP server exposing local usage reports and saver controls."""

from __future__ import annotations

import json
import sys
from typing import Any

from tokenops_codex import code_context, rtk, store, usage

TOOLS = [
    {
        "name": "code_context",
        "description": "Build a bounded local task-ranked code map with hash-checked source references. Auto (default) discovers package boundaries from manifests where available, ranks scopes by confidence, boosts similarly relevant scopes, and retains cross-package matches. If confidence is weak or an outside candidate is close to the best preferred-scope result, it falls back to unweighted repo-wide ranking in the same call. Use all when tracing callers/callees across packages or refactoring shared interfaces; it ranks packages equally. Use for unfamiliar or large code areas; for a known file under about 150 lines, a direct read is usually faster. Read-only. Check scope_hint, scan_limited, results_truncated, and scopes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1},
                "repo_path": {"type": "string", "default": "."},
                "budget": {"type": "integer", "minimum": 100, "maximum": 5000, "default": 800},
                "scope_mode": {"type": "string", "enum": ["auto", "all"], "default": "auto"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "expand_context",
        "description": "Expand one code_context reference into current source and attached comments. Rejects stale references and limits each slice to 80 lines. Check range_quality, range_complete, and range_warning: Python uses AST ranges, common brace languages use a brace-balanced heuristic, and unsupported syntax returns only a declaration line. Do not edit from an incomplete range; read or expand exact source first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref_id": {"type": "string", "minLength": 1, "maxLength": 4096},
                "repo_path": {"type": "string", "default": "."},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "line_count": {"type": "integer", "minimum": 1, "maximum": 80, "default": 80},
            },
            "required": ["ref_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "usage_report",
        "description": "Read local Codex token usage and TokenOps experiment results. Stores no prompts or transcript.",
        "inputSchema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 365}},
            "additionalProperties": False,
        },
    },
    {
        "name": "saver_mode",
        "description": "Set TokenOps saver mode: off, on, or experiment (randomized RTK sessions).",
        "inputSchema": {
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": ["off", "on", "experiment"]}},
            "required": ["mode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "saver_status",
        "description": "Show TokenOps saver mode and whether the RTK adapter is available.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def handle(message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle the MCP methods used by Codex and return a JSON-RPC response."""
    if not isinstance(message, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid request"},
        }
    method = message.get("method")
    request_id = message.get("id")
    if method == "notifications/initialized" or method == "notifications/cancelled":
        return None
    if method == "initialize":
        params = message.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _invalid_params(request_id)
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "tokenops-codex", "version": "0.2.0"},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _invalid_params(request_id)
        return _call(request_id, params)
    if request_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _call(request_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    arguments = params.get("arguments", {})
    if arguments is None:
        arguments = {}
    try:
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be an object")
        if name == "code_context":
            result = code_context.extract(
                arguments.get("query", ""),
                arguments.get("repo_path", "."),
                arguments.get("budget", 800),
                arguments.get("scope_mode", "auto"),
            )
        elif name == "expand_context":
            result = code_context.expand(
                arguments.get("ref_id", ""),
                arguments.get("repo_path", "."),
                arguments.get("offset", 0),
                arguments.get("line_count", 80),
            )
        elif name == "usage_report":
            result = usage.report(int(arguments.get("days", 30)))
        elif name == "saver_mode":
            mode = str(arguments.get("mode", ""))
            if mode != "off" and not rtk.status().startswith("available"):
                raise ValueError(f"Cannot enable saver mode: RTK is {rtk.status()}")
            result = {"mode": store.set_mode(mode)["mode"]}
        elif name == "saver_status":
            result = {
                "mode": store.config().get("mode", "off"),
                "rtk": rtk.status(),
                "code_context": code_context.status(),
            }
        else:
            raise ValueError(f"Unknown TokenOps tool: {name}")
        content = [
            {"type": "text", "text": json.dumps(result, separators=(",", ":"), sort_keys=True)}
        ]
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"content": content, "isError": False},
        }
    except (OSError, TypeError, ValueError) as error:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"content": [{"type": "text", "text": str(error)}], "isError": True},
        }


def _invalid_params(request_id: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32602, "message": "Invalid params: expected an object"},
    }


def main() -> None:
    for line in sys.stdin:
        try:
            message = json.loads(line)
            result = handle(message)
            if result is not None:
                sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
                sys.stdout.flush()
        except (json.JSONDecodeError, TypeError, ValueError):
            continue


if __name__ == "__main__":
    main()
