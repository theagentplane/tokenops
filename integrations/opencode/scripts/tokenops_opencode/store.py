"""Read opencode's session database (``~/.local/share/opencode/opencode.db``, SQLite, opencode 1.2+).

``session`` rows carry ``directory`` and ``parent_id`` (set for a subagent's session). ``message``
rows hold JSON ``data``: ``role`` ``user`` or ``assistant``; an assistant message is one model call
with ``modelID``, ``time.completed`` (ms) and ``tokens`` {input, output, reasoning, cache: {read,
write}}. ``input`` excludes cached tokens; reasoning is billed as output. ``part`` rows hold what
was typed (``type: text``) and tool calls (``type: tool``, with ``state.input`` and
``state.output``). The database is opened read-only, so a running opencode is never disturbed.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing

from tokenops_core import overhead
from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, project_name, prompts

SHELL = "bash"
#: Reports TokenOps puts in the conversation start with this; they are not typed prompts.
MARK = "TokenOps"


def path() -> str:
    env = os.environ.get("OPENCODE_DB")
    if env:
        return env
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(base, "opencode", "opencode.db")


def _connect(db: str) -> sqlite3.Connection | None:
    if not os.path.exists(db):
        return None
    try:
        uri = "file:" + db.replace("\\", "/") + "?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        return None


def usage(t: dict) -> dict:
    cache = t.get("cache") or {}
    return {
        "input_tokens": t.get("input") or 0,
        "cache_read_input_tokens": cache.get("read") or 0,
        "cache_creation_input_tokens": cache.get("write") or 0,
        "output_tokens": (t.get("output") or 0) + (t.get("reasoning") or 0),
    }


def _json(raw: str) -> dict:
    try:
        o = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return o if isinstance(o, dict) else {}


def _typed_text(parts: list[dict]) -> str | None:
    text = " ".join(
        str(p.get("text", "")) for p in parts if p.get("type") == "text" and not p.get("synthetic")
    )
    text = " ".join(text.split())
    return None if not text or text.startswith(MARK) else text


def _events(con: sqlite3.Connection, session_id: str, sub: bool) -> tuple[list, tuple[int, int]]:
    parts: dict[str, list[dict]] = {}
    tool = rtk = 0
    q = "select message_id, data from part where session_id = ? order by time_created, id"
    for mid, raw in con.execute(q, (session_id,)):
        p = _json(raw)
        parts.setdefault(mid, []).append(p)
        if p.get("type") == "tool":
            state = p.get("state") or {}
            n = len(str(state.get("output") or ""))
            tool += n
            command = str((state.get("input") or {}).get("command", ""))
            rtk += n if p.get("tool") == SHELL and RTK_CMD.match(command) else 0
    events: list = []
    q = "select id, time_created, data from message where session_id = ? order by time_created, id"
    for mid, created, raw in con.execute(q, (session_id,)):
        m = _json(raw)
        if m.get("role") == "user":
            text = None if sub else _typed_text(parts.get(mid, []))
            if text:
                events.append(Typed(created / 1000, text))
        elif m.get("role") == "assistant" and m.get("tokens"):
            u = usage(m["tokens"])
            if not any(u.values()):
                continue  # an aborted call that never reached the model
            done = (m.get("time") or {}).get("completed") or created
            events.append(Used(done / 1000, mid, m.get("modelID") or "", u, sub))
    return events, (tool, rtk)


def read(session_id: str, db: str | None = None) -> tuple[list, tuple[int, int]]:
    """One session's events in order, and (tool output chars, chars from RTK-able commands)."""
    con = _connect(db or path())
    if con is None:
        return [], (0, 0)
    with closing(con):
        try:
            row = con.execute(
                "select parent_id from session where id = ?", (session_id,)
            ).fetchone()
            return _events(con, session_id, bool(row and row[0]))
        except sqlite3.Error:
            return [], (0, 0)


def _family(con: sqlite3.Connection, session_id: str) -> list[str]:
    """The session a subagent works for, then every session under it."""
    top = session_id
    for _ in range(10):  # subagents can start subagents
        row = con.execute("select parent_id from session where id = ?", (top,)).fetchone()
        if not row or not row[0]:
            break
        top = row[0]
    ids, todo = [top], [top]
    while todo:
        rows = con.execute("select id from session where parent_id = ?", (todo.pop(),))
        new = [r[0] for r in rows if r[0] not in ids]
        ids += new
        todo += new
    return ids


def root(session_id: str) -> str:
    con = _connect(path())
    if con is None:
        return session_id
    with closing(con):
        try:
            return _family(con, session_id)[0]
        except sqlite3.Error:
            return session_id


def family_events(session_id: str) -> list[list]:
    """The events of a session and of every subagent's session under it, one list per session."""
    con = _connect(path())
    if con is None:
        return []
    with closing(con):
        try:
            return [_events(con, sid, i > 0)[0] for i, sid in enumerate(_family(con, session_id))]
        except sqlite3.Error:
            return []


def mcp_logs(since: float, project: str) -> list[str]:
    """The tool calls made since ``since`` in ``project`` ('' for all), one record per line, for the
    ``mcp`` saver: opencode keeps every session in one database."""
    con = _connect(path())
    if con is None:
        return []
    with closing(con):
        try:
            rows = con.execute(
                "select s.directory, p.data from part p join session s on s.id = p.session_id "
                "where s.time_updated >= ? and p.time_created >= ?",
                (int(since * 1000), int(since * 1000)),
            ).fetchall()
        except sqlite3.Error:
            return []
    if not rows:
        return []
    kept = [
        data
        for folder, data in rows
        if '"tool"' in data and overhead.in_project([folder], project, str)
    ]
    ran = overhead.in_project([folder for folder, _ in rows], project, str)
    return [overhead.Text("\n".join(kept))] if ran else []


def find(days: int = 7, top: int = 3, db: str | None = None):
    """(worst prompts, all prompts, tool output chars, RTK-able chars) over the last ``days``."""
    cutoff = time.time() - days * 86400
    con = _connect(db or path())
    out: list[Prompt] = []
    tool = rtk = 0
    if con is not None:
        with closing(con):
            try:
                rows = con.execute(
                    "select id, parent_id, directory from session where time_updated >= ? "
                    "order by time_created",
                    (int(cutoff * 1000),),
                ).fetchall()
                seen: set[str] = set()
                for sid, parent, directory in rows:
                    events, (t, r) = _events(con, sid, bool(parent))
                    tool += t
                    rtk += r
                    out += prompts(events, sid, project_name(directory), seen)
            except sqlite3.Error:
                pass
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
