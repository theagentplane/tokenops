"""Read Copilot CLI session logs (``~/.copilot/session-state/<session id>/events.jsonl``).

One JSON event per line, each with ``type``, ``data``, ``id`` and ``timestamp`` (ISO 8601).
``session.start`` has ``data.context.cwd``; ``user.message`` has the typed ``data.content``;
``session.usage_record`` is one model call: ``data.usage`` with ``model``, ``inputTokens``
(cached tokens included), ``cacheReadTokens``, ``cacheWriteTokens`` and ``outputTokens``
(reasoning included). ``tool.execution_start`` carries ``toolName`` and ``arguments`` (a shell
tool's ``command``); ``tool.execution_complete`` carries ``result.content``, what the model read.
Copilot Chat in VS Code runs the same engine and writes the same files; only ``client_name`` in the
session's ``workspace.yaml`` (``vscode-agent-host``) tells them apart.
Copilot writes model ids with dots (``claude-sonnet-4.5``); prices use dashes for Claude.

Each ``session.usage_record`` also records what the call was billed: ``copilotUsage.totalNanoAiu``
(billionths of an AI credit; GitHub prices one AI credit at $0.01) and, per token type,
``tokenDetails`` rates (``costPerBatch`` nano-credits per ``batchSize`` tokens). Where
``aiCreditsStatus`` is ``complete``, the call costs that amount and the model is priced at those
rates (``prices.bill``); other calls fall back to API list prices.

Copilot also records how long each call's prompt cache lives, which it chooses per model on its
service: ``usage.cacheExpiresAt`` on most usage records (the call's time plus the lifetime),
``usage.cacheTtlSeconds`` on a few, and ``modelCacheState[]`` (``modelId``, ``cacheTtlSeconds``)
on ``session.usage_checkpoint``. ``ttl`` reads them in that order, so a break is judged against
the lifetime Copilot used (30 minutes in logs from December 2026) rather than a guess.
"""

from __future__ import annotations

import glob
import json
import math
import os
import time

from tokenops_core import overhead, prices
from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, project_name, prompts

SHELLS = ("powershell", "bash")
#: Reports TokenOps shows start with this; they are not typed prompts.
MARK = "TokenOps"
CREDIT_USD = 0.01  # one GitHub AI credit
NANO = 1e9  # nano-credits per credit
_TYPES = {"input": "input", "cache_read": "cache_read", "output": "output"}


def home() -> str:
    return os.environ.get("COPILOT_HOME") or os.path.join(os.path.expanduser("~"), ".copilot")


def model_id(model: str) -> str:
    m = (model or "").strip()
    return m.replace(".", "-") if m.startswith("claude-") else m


def usage(u: dict) -> dict:
    read = u.get("cacheReadTokens") or 0
    write = u.get("cacheWriteTokens") or 0
    return {
        "input_tokens": max(0, (u.get("inputTokens") or 0) - read - write),
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "output_tokens": u.get("outputTokens") or 0,
    }


def rates(details: object) -> dict[str, float] | None:
    """USD per million tokens by type, from a record's ``tokenDetails``; None if one is missing."""
    row: dict[str, float] = {}
    for d in details if isinstance(details, list) else ():
        key = _TYPES.get((d or {}).get("tokenType")) if isinstance(d, dict) else None
        size, cost = (d.get("batchSize"), d.get("costPerBatch")) if key else (0, None)
        if key and size and isinstance(cost, (int, float)):
            row[key] = cost / size * 1e6 / NANO * CREDIT_USD
    return row if len(row) == len(_TYPES) else None


def billed(u: dict, model: str) -> float | None:
    """What one call was billed in USD, or None; learns the model's billed rates on the way."""
    cu = u.get("copilotUsage") or {}
    nano = cu.get("totalNanoAiu") if isinstance(cu, dict) else None
    if not isinstance(nano, (int, float)) or u.get("aiCreditsStatus", "complete") != "complete":
        return None
    row = rates(cu.get("tokenDetails"))
    if row:
        prices.bill(model, row)
    return nano / NANO * CREDIT_USD


def ttl(u: dict, at: float | None) -> int | None:
    """One call's cache lifetime in seconds, from its usage record, or None."""
    expires = epoch(u.get("cacheExpiresAt")) if isinstance(u.get("cacheExpiresAt"), str) else None
    if expires and at and expires > at:
        # Copilot counts from the request's start; the record is stamped at its end.
        return int(math.ceil((expires - at) / 60) * 60)
    t = u.get("cacheTtlSeconds")
    return int(t) if isinstance(t, (int, float)) and t > 0 else None


def checkpoint_ttls(data: dict) -> dict[str, int]:
    """Cache lifetime per model from a ``session.usage_checkpoint``'s ``modelCacheState``."""
    out: dict[str, int] = {}
    for m in data.get("modelCacheState") or ():
        t = m.get("cacheTtlSeconds") if isinstance(m, dict) else None
        if isinstance(t, (int, float)) and t > 0 and m.get("modelId"):
            out[model_id(m["modelId"])] = int(t)
    return out


def read(path: str) -> tuple[list, tuple[int, int], str]:
    """(events in log order, (tool output chars, chars from RTK-able commands), cwd)."""
    events: list = []
    commands: dict[str, str] = {}
    tool = rtk = 0
    cwd = ""
    by_model: dict[str, int] = {}
    try:
        f = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return [], (0, 0), ""
    with f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            kind, data = o.get("type"), o.get("data") or {}
            if kind == "session.start":
                cwd = (data.get("context") or {}).get("cwd") or cwd
            elif kind == "user.message":
                text = " ".join(str(data.get("content") or "").split())
                if text and not text.startswith(MARK):
                    events.append(Typed(epoch(o.get("timestamp")), text))
            elif kind == "session.usage_record":
                u = data.get("usage") or {}
                sub = bool(u.get("agentId") or data.get("agentId"))
                uid = (u.get("accounting") or {}).get("usageId") or o.get("id") or ""
                model = model_id(u.get("model"))
                spent = usage(u)
                cost = billed(u, model)
                if cost is not None:
                    spent["billed_usd"] = cost
                at = epoch(o.get("timestamp"))
                events.append(Used(at, uid, model, spent, sub, ttl(u, at)))
            elif kind == "session.usage_checkpoint":
                by_model.update(checkpoint_ttls(data))
            elif kind == "tool.execution_start":
                args = data.get("arguments") or {}
                if data.get("toolName") in SHELLS and isinstance(args, dict):
                    commands[data.get("toolCallId") or ""] = str(args.get("command") or "")
            elif kind == "tool.execution_complete":
                n = len(str((data.get("result") or {}).get("content") or ""))
                tool += n
                rtk += n if RTK_CMD.match(commands.get(data.get("toolCallId") or "", "")) else 0
    for e in events:  # calls whose record left the lifetime out: the checkpoint's, per model
        if isinstance(e, Used) and e.ttl is None:
            e.ttl = by_model.get(e.model)
    return events, (tool, rtk), cwd


def session_log(session_id: str) -> str:
    return os.path.join(home(), "session-state", session_id, "events.jsonl")


def files() -> list[str]:
    return glob.glob(os.path.join(home(), "session-state", "*", "events.jsonl"))


def mcp_logs(since: float, project: str) -> list[str]:
    """Session logs written since ``since``, for the ``mcp`` saver. Every project's: the agent's own
    switch covers them all."""
    return overhead.written_since(files(), since)


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in files() if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, (t, r), cwd = read(path)
        tool += t
        rtk += r
        out += prompts(events, path, project_name(cwd), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
