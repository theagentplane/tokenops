"""The local ledger the hooks write and the doctor reads: ``turns.jsonl`` in the data folder.

Cursor's transcripts carry no token usage, so the hooks record what they see, one JSON object
per line, keyed by Cursor's ``conversation_id`` (``c``) and ``generation_id`` (``g``, one turn):

* ``{"k": "p", ...}`` a prompt the user sent (``beforeSubmitPrompt``): ``text`` (first 300
  characters) and ``cwd``;
* ``{"k": "t", ...}`` a tool call (``postToolUse``): ``n`` characters of output, ``rtk`` whether
  the command was one RTK compacts, ``mcp`` true for an MCP tool (Cursor's tool names do not say
  which server). Each tool call means one more model call in the turn;
* ``{"k": "u", ...}`` the turn's tokens (``afterAgentResponse`` or ``stop``): ``m`` model,
  ``in`` input (cache reads and writes included, as Cursor reports it), ``cr``, ``cw``, ``out``.

Cursor's token counts are cumulative for the turn, and both hooks may carry them, so the reader
keeps the largest record per turn: a turn is never counted twice. Subagents and reasoning tokens
are not in them. Nothing here leaves the machine.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field

from tokenops_core import overhead, settings
from tokenops_core.calls import Call, Prompt, new_call, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import project_name

FILE = "turns.jsonl"
TEXT_CHARS = 300
#: Cursor's reasoning and speed suffixes, which the price table does not have.
_SUFFIX = re.compile(r"-(thinking|high|medium|low|max|fast|xhigh|preview)$")
#: Grok and Composer bill fast mode and Grok 4.7's long context at their own rates, so those
#: suffixes stay, in the price table's order: ``grok-4.7-500k-fast``.
_OWN_RATES = re.compile(r"^(composer|grok)-")
_OWN_SUFFIX = re.compile(r"-(thinking|high|medium|low|max|xhigh|preview)$")
#: Models whose cache writes cost the same as input: Grok Build's models page lists no cache-write
#: rate for xAI's and Cursor's own models.
_NO_WRITE_PREMIUM = ("grok-", "composer-")
_DOTTED = re.compile(r"^(composer|grok)-(\d+)-(\d+)(?=-|$)")
_CLAUDE_OLD = re.compile(r"^claude-(\d+)(?:[.-](\d+))?-(opus|sonnet|haiku|fable|mythos)$")


def path() -> str:
    return str(settings.data_dir() / FILE)


def mcp_logs(since: float, project: str) -> list[str]:
    """The ledger, when written since ``since``, for the ``mcp`` saver."""
    return overhead.written_since([path()], since)


def append(row: dict) -> None:
    try:
        with open(path(), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), **row}) + "\n")
    except OSError:
        pass  # fail open: a ledger that cannot be written must not break the session


def model_id(model: str) -> str:
    """Cursor's model name as the price table spells it: ``claude-4.5-sonnet-thinking`` is
    ``claude-sonnet-4-5``. Names TokenOps has no price for are kept, and flagged in the report."""
    m = (model or "").strip().lower().removeprefix("cursor-")
    if _OWN_RATES.match(m):
        return _own_rates_id(m)
    while _SUFFIX.search(m):
        m = _SUFFIX.sub("", m)
    old = _CLAUDE_OLD.match(m)
    if old:
        major, minor, family = old.groups()
        m = f"claude-{family}-{major}" + (f"-{minor}" if minor else "")
    return m.replace(".", "-") if m.startswith("claude-") else m


def _own_rates_id(m: str) -> str:
    """``grok-4-7-fast-500k-high`` is ``grok-4.7-500k-fast``; ``cursor-composer-2-5`` is
    ``composer-2.5``."""
    while _OWN_SUFFIX.search(m):
        m = _OWN_SUFFIX.sub("", m)
    m = _DOTTED.sub(r"\1-\2.\3", m)
    return m.replace("-fast-500k", "-500k-fast")


def _int(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def usage_row(payload: dict) -> dict | None:
    """A ``u`` row from a hook payload, or None when it has no token counts (Cursor's CLI)."""
    inp, out = _int(payload.get("input_tokens")), _int(payload.get("output_tokens"))
    if inp is None and out is None:
        return None
    return {
        "k": "u",
        **ids(payload),
        "m": payload.get("model_id") or payload.get("model") or "",
        "in": inp or 0,
        "cr": _int(payload.get("cache_read_tokens")) or 0,
        "cw": _int(payload.get("cache_write_tokens")) or 0,
        "out": out or 0,
        "cwd": cwd(payload),
    }


def ids(payload: dict) -> dict:
    return {"c": payload.get("conversation_id") or "", "g": payload.get("generation_id") or ""}


def cwd(payload: dict) -> str:
    roots = payload.get("workspace_roots")
    if isinstance(roots, list) and roots and isinstance(roots[0], str):
        return roots[0]
    return payload.get("cwd") or os.environ.get("CURSOR_PROJECT_DIR") or ""


def usage(row: dict) -> dict:
    """A ``u`` row in the core's usage shape (``input_tokens`` without cached tokens). Grok and
    Composer cache writes are plain input."""
    read, write = row.get("cr") or 0, row.get("cw") or 0
    premium = not model_id(row.get("m", "")).startswith(_NO_WRITE_PREMIUM)
    return {
        "input_tokens": max(0, (row.get("in") or 0) - read - (write if premium else 0)),
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write if premium else 0,
        "output_tokens": row.get("out") or 0,
    }


@dataclass
class Turn:
    conversation: str
    generation: str
    start: float | None = None  # when the prompt was sent
    end: float | None = None  # when the turn's usage arrived
    text: str = ""
    cwd: str = ""
    tools: int = 0
    row: dict | None = None


@dataclass
class Conversation:
    id: str
    turns: list[Turn] = field(default_factory=list)
    tool_chars: int = 0
    rtk_chars: int = 0


def read(since: float = 0.0, conversation: str = "") -> dict[str, Conversation]:
    """The ledger, by conversation, turns in order. Rows older than ``since`` are skipped."""
    out: dict[str, Conversation] = {}
    turns: dict[tuple[str, str], Turn] = {}
    try:
        f = open(path(), encoding="utf-8", errors="ignore")
    except OSError:
        return out
    with f:
        for raw in f:
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(r, dict) or (r.get("ts") or 0) < since:
                continue
            c, g = str(r.get("c") or ""), str(r.get("g") or "")
            if conversation and c != conversation:
                continue
            conv = out.setdefault(c, Conversation(c))
            if r.get("k") == "t":
                n = _int(r.get("n")) or 0
                conv.tool_chars += n
                conv.rtk_chars += n if r.get("rtk") else 0
            key = (c, g or f"ts-{r.get('ts')}")
            turn = turns.get(key)
            if turn is None:
                turn = turns[key] = Turn(c, g)
                conv.turns.append(turn)
            kind = r.get("k")
            if kind == "p":
                turn.start, turn.text = r.get("ts"), str(r.get("text") or "")
                turn.cwd = r.get("cwd") or turn.cwd
            elif kind == "t":
                turn.tools += 1
            elif kind == "u":
                total = (r.get("in") or 0) + (r.get("out") or 0)
                had = turn.row
                if had is None or total >= (had.get("in") or 0) + (had.get("out") or 0):
                    turn.row, turn.end = r, r.get("ts")
                turn.cwd = turn.cwd or r.get("cwd") or ""
    for conv in out.values():
        conv.turns.sort(key=lambda t: t.start or t.end or 0)
    return out


def calls(conv: Conversation) -> list[Call]:
    """One priced ``Call`` per turn with usage. It stands for 1 + the turn's tool calls model
    calls (``Call.n``); its gap is the time from the previous turn's end to this prompt, which is
    how long the prompt cache sat unused."""
    out: list[Call] = []
    prev_end: float | None = None
    for t in conv.turns:
        if t.row is None or t.end is None:
            continue
        sent = t.start or t.end
        gap = sent - prev_end if prev_end is not None else None
        prev_end = t.end
        out.append(new_call(t.end, model_id(t.row.get("m", "")), usage(t.row), gap, n=1 + t.tools))
    return out


def prompts(conv: Conversation) -> list[Prompt]:
    found = []
    priced = iter(calls(conv))
    for t in conv.turns:
        if t.row is None or t.end is None:
            continue
        p = Prompt(t.start or t.end, " ".join(t.text.split()), project_name(t.cwd), conv.id)
        p.calls.append(next(priced))
        found.append(p)
    return found


def last_response(conversation: str) -> dict | None:
    """The newest turn, for the resume guard: its end, model and average context per call."""
    conv = read(time.time() - 86400, conversation).get(conversation)
    found = calls(conv) if conv else []
    if not found:
        return None
    c = found[-1]
    return {"ts": c.ts, "model": c.model, "context": c.ctx, "ttl": c.ttl}


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    out: list[Prompt] = []
    tool = rtk = 0
    for conv in read(cutoff).values():
        tool += conv.tool_chars
        rtk += conv.rtk_chars
        out += prompts(conv)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk


def is_rtk(command: str) -> bool:
    """A command RTK compacts, also once saver mode has rewritten it (``rtk git status``)."""
    return bool(RTK_CMD.match(re.sub(r"^\s*rtk\s+", "", command or "")))
