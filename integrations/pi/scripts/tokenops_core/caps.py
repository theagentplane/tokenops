"""Spend caps: how much an agent may spend, on what, and over which time (ADR 0031).

``config.json`` holds a list, so several caps apply at once::

    {"caps": [{"usd": 20, "per": "week", "project": "shop"},
              {"usd": 5, "per": "day", "model": "opus"},
              {"usd": 10, "per": "hours", "hours": 8, "from": 1798000000.0}]}

``per`` is the time frame: ``session``, ``day`` and ``week`` (local time, weeks start on Monday) or
``hours``, which runs once from ``from``. ``from`` also starts any other frame late ("from now").
``project`` and ``model`` narrow what counts. ``session`` ties a cap to one session. ``plus`` is what
``cap +5`` adds: the cap then lets through that much more spend from that moment, whatever was spent
before. The single ``{"cap": {"usd": 5, "per": "day"}}`` of earlier versions is still read.

A session cap needs only the session's own log. The other frames span sessions, so each session with
a cap leaves its spend per minute in ``spend/<session>.json``, and setting such a cap saves what the
logs show was spent before that moment in ``spend/_before.json``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import settings, surface
from .sessions import project_name

FRAMES = ("session", "day", "week", "hours")
USAGE = (
    "Use: cap <dollars> [session|day|week|<N>h] [now] [project] [model <name>], "
    "cap +<dollars>, or cap off [number]"
)
_BEFORE = "_before.json"
_KEEP_DAYS = 9  # a week and its edges: older spend files are deleted
#: Tool calls that may run for a TokenOps command the user typed, where the model runs the command.
COMMAND_CALLS = 8
#: A TokenOps command, as each agent spells it: /tokenops:saver, $tokenops:saver, /tokenops-saver.
_COMMAND = re.compile(r"\s*[/$]tokenops[:-]")


def load(config: dict | None = None) -> list[dict]:
    """The caps that are set, valid ones only."""
    config = settings.load_config() if config is None else config
    raw = config.get("caps")
    if not isinstance(raw, list):
        raw = [config.get("cap")]
    return [c for c in raw if isinstance(c, dict) and _usd(c) and c.get("per", "session") in FRAMES]


def _usd(cap: dict) -> float:
    try:
        usd = float(cap.get("usd") or 0)
    except (TypeError, ValueError):
        return 0.0
    return usd if usd > 0 and math.isfinite(usd) else 0.0


# ---- what a cap covers ------------------------------------------------------- #


def window(cap: dict, now: float) -> tuple[float, float]:
    """The time a cap counts at ``now``: (start, end), in epoch seconds."""
    per, since = cap.get("per", "session"), float(cap.get("from") or 0)
    if per == "session":
        return since, math.inf
    if per == "hours":
        return since, since + float(cap.get("hours") or 0) * 3600
    day = dt.datetime.fromtimestamp(now).date()
    if per == "week":
        day -= dt.timedelta(days=day.weekday())
    end = day + dt.timedelta(days=7 if per == "week" else 1)
    return max(_midnight(day), since), _midnight(end)


def _midnight(day: dt.date) -> float:
    return dt.datetime.combine(day, dt.time.min).timestamp()  # local time


def ended(cap: dict, now: float) -> bool:
    return now >= window(cap, now)[1]


def is_model(cap: dict, model: str) -> bool:
    return str(cap.get("model") or "").lower() in (model or "").lower()


def shared(cap: dict) -> bool:
    """Whether other sessions' spend counts too."""
    return cap.get("per", "session") != "session"


def scope(cap: dict) -> str:
    """What the cap covers, in words: "today on models named 'opus' in project shop"."""
    per, since = cap.get("per", "session"), cap.get("from")
    words = {"session": "in this session", "day": "today", "week": "this week"}.get(per, "")
    if per == "hours":
        words = f"in the {float(cap.get('hours') or 0):g} hours from {_clock(since)}"
    elif since:
        words += f" since {_clock(since)}"
    if cap.get("model"):
        words += f" on models named '{cap['model']}'"
    if cap.get("project"):
        words += f" in project {cap['project']}"
    return words


def _clock(ts: float | None) -> str:
    at, today = dt.datetime.fromtimestamp(float(ts or 0)), dt.date.today()
    return at.strftime("%H:%M" if at.date() == today else "%d %b %H:%M")


# ---- spend, across sessions ---------------------------------------------------- #

Row = tuple[float, str, float]  # (time, model, USD)


def _folder():
    folder = settings.data_dir() / "spend"
    folder.mkdir(exist_ok=True)
    return folder


def _file(session: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", session)[:120] + ".json"


def _save(name: str, data: dict) -> None:
    """Tool calls run at the same time, so each write has a temporary file of its own."""
    folder = _folder()
    tmp = folder / f"{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, folder / name)
    except OSError:  # Windows: another hook has the file open; the next call writes it
        tmp.unlink(missing_ok=True)


def by_minute(rows: Iterable[Row]) -> list[Row]:
    """The same spend in at most one row per minute and model, at the minute's last call."""
    total: dict[tuple[int, str], Row] = {}
    for ts, model, usd in rows:
        key = (int(ts // 60), model)
        had = total.get(key, (ts, model, 0.0))
        total[key] = (max(ts, had[0]), model, had[2] + usd)
    return sorted(total.values())


def record(session: str, project: str, rows: list[Row], now: float) -> None:
    """Leave this session's spend where the caps of other sessions find it."""
    recent = [r for r in rows if r[0] >= now - _KEEP_DAYS * 86400]
    data = {"id": session, "project": project, "rows": by_minute(recent)}
    _save(_file(session), data)


def record_before(prompts: list, now: float) -> None:
    """Save what the logs show was spent before ``now``. ``prompts``: a doctor's (``calls.Prompt``)."""
    spent: dict[tuple[str, str], list[Row]] = {}
    for p in prompts:
        rows = spent.setdefault((p.session, p.project), [])
        rows += [(c.ts, c.model, c.cost) for c in p.calls if c.ts < now]
    sessions = [
        {"id": session, "project": project, "rows": by_minute(rows)}
        for (session, project), rows in spent.items()
    ]
    _save(_BEFORE, {"at": now, "sessions": sessions})
    for path in _folder().iterdir():  # housekeeping, once per ``cap`` command
        try:
            if path.stat().st_mtime < now - _KEEP_DAYS * 86400:
                path.unlink()
        except OSError:
            pass


def _same(session: str, log: str, key: str) -> bool:
    """Whether a log in ``_before.json`` is this session's: named by its id, or by its path."""
    return bool(session) and session in key or bool(log) and _norm(log) == _norm(key)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def others(session: str, log: str, start: float) -> list[tuple[str, Row]]:
    """(project, row) for every other session's spend since ``start``."""
    out: list[tuple[str, Row]] = []
    before = settings._read(_folder() / _BEFORE)
    at = before.get("at") or 0.0
    for s in before.get("sessions") or []:
        if not _same(session, log, s.get("id") or ""):
            out += [(s.get("project") or "", tuple(r)) for r in s["rows"] if r[0] >= start]
    mine = _file(session)
    for path in _folder().glob("*.json"):
        try:
            if path.name in (_BEFORE, mine) or path.stat().st_mtime < start:
                continue
        except OSError:
            continue
        s = settings._read(path)
        rows = s.get("rows") or []
        out += [(s.get("project") or "", tuple(r)) for r in rows if r[0] >= max(start, at)]
    return out


# ---- the check ------------------------------------------------------------------ #


@dataclass
class Reached:
    cap: dict
    spent: float
    limit: float  # the cap, or where ``cap +<dollars>`` moved it

    def key(self) -> str:
        return json.dumps([self.cap, round(self.limit, 4)], sort_keys=True)


def check(
    caps: list[dict],
    rows: list[Row],
    session: str = "",
    project: str = "",
    log: str = "",
    now: float | None = None,
) -> list[Reached]:
    """The caps this session's next step would pass. ``rows``: the session's own spend."""
    return [r for r in totals(caps, rows, session, project, log, now) if r.spent >= r.limit]


def totals(
    caps: list[dict],
    rows: list[Row],
    session: str = "",
    project: str = "",
    log: str = "",
    now: float | None = None,
) -> list[Reached]:
    """What was spent under each cap that covers this session."""
    now = time.time() if now is None else now
    caps = [c for c in caps if not ended(c, now) and _covers(c, session, project)]
    starts = [window(c, now)[0] for c in caps if shared(c)]
    rest = others(session, log, min(starts)) if starts else []
    out = []
    for cap in caps:
        counted = list(rows)
        if shared(cap):
            counted += [r for name, r in rest if not cap.get("project") or name == cap["project"]]
        start, end = window(cap, now)
        counted = [r for r in counted if start <= r[0] < end and is_model(cap, r[1])]
        spent, limit = sum(r[2] for r in counted), _usd(cap)
        plus = cap.get("plus") or {}
        at = float(plus.get("from") or 0)
        if at >= start and plus.get("session") in (None, "", session):
            later = sum(r[2] for r in counted if r[0] >= at)
            limit = max(limit, spent - later + _usd(plus))
        # float sums: $0.10 three times must reach a cap of $0.30
        out.append(Reached(cap, spent, limit - 1e-9))
    return out


def _covers(cap: dict, session: str, project: str) -> bool:
    if cap.get("session") and cap["session"] != session:
        return False
    return not cap.get("project") or cap["project"] == project


# ---- what the user and the model read ----------------------------------------------- #


def _money(usd: float) -> str:
    """Two decimals, or enough of them that an amount under a cent does not read as $0.00."""
    return f"${usd:.2f}" if usd >= 0.01 or usd <= 0 else f"${usd:.4f}"


def command() -> str:
    return surface.current().saver.rsplit(" ", 1)[0]


def more(cap: dict) -> str:
    """The command that goes on for about half the cap again."""
    return f"{command()} cap +{max(1, math.ceil(_usd(cap) / 2))}"


def held(reached: list[Reached]) -> str:
    """Why a message was held, and how to go on."""
    first = reached[0]
    lines = [
        f"TokenOps: you have spent {_money(r.spent)} {scope(r.cap)}, at API list prices; your cap is "
        f"{_money(r.limit)}."
        for r in reached
    ]
    go_on = more(first.cap)
    lines.append(f"  - To go on: {go_on} (${go_on.rsplit('+', 1)[1]} more from now), or cap off.")
    if all(r.cap.get("model") for r in reached):
        lines.append("  - Or switch to another model and send the message again.")
    else:
        lines.append("  - Messages are held until then; sending this one again does not help.")
    return "\n".join(lines)


def refused(reached: list[Reached]) -> str:
    """What the model reads instead of a tool's result."""
    r = reached[0]
    return (
        f"TokenOps: spend cap reached. {_money(r.spent)} spent {scope(r.cap)}; the user's cap is "
        f"{_money(r.limit)}. Every tool call is refused from here on, so do not try another tool. "
        "Reply now with a short summary: what is done, what is left, and anything half finished. "
        f"End by telling the user that `{more(r.cap)}` lets you go on."
    )


def status_lines(config: dict | None = None, now: float | None = None) -> list[str]:
    """One line per cap, numbered as ``cap off <number>`` takes them."""
    now = time.time() if now is None else now
    out = []
    for n, cap in enumerate(load(config), 1):
        per = cap.get("per", "session")
        line = f"{_money(_usd(cap))} per {per}"
        if per == "hours":
            line = f"{_money(_usd(cap))} {scope({**cap, 'model': '', 'project': ''})}"
        elif cap.get("session") or cap.get("from"):
            this = " in this session" if cap.get("session") else f" per {per}"
            line = f"{_money(_usd(cap))}{this}, from {_clock(cap.get('from'))}"
        line += f", models named '{cap['model']}'" if cap.get("model") else ""
        line += f", project {cap['project']}" if cap.get("project") else ""
        plus = cap.get("plus") or {}
        if ended(cap, now):
            line += " (ended)"
        elif plus and float(plus.get("from") or 0) >= window(cap, now)[0]:
            line += f", or {_money(_usd(plus))} more from {_clock(plus.get('from'))}"
        if shared(cap) and not ended(cap, now):
            total = totals([cap], [], "", cap.get("project") or "", "", now)[0].spent
            line += f": {_money(total)} spent"
        out.append(f"  Spend cap {n}:  {line}")
    return out


# ---- a TokenOps command at the limit -------------------------------------------------- #


def note_prompt(session: str, prompt: str) -> bool:
    """Whether the user typed a TokenOps command, which runs at the limit too: it lifts the cap.

    Where the model runs the command (Codex and Copilot CLI skills), its next few tool calls are
    let through. Only a typed message counts, so the agent cannot lift its own cap.
    """
    typed = bool(_COMMAND.match(prompt))
    state = settings.load_session(session)
    if typed or "cap_command" in state:
        state.pop("cap_command", None)
        if typed:
            state["cap_command"] = COMMAND_CALLS
        settings.save_session(session, state)
    return typed


def in_command(session: str) -> bool:
    state = settings.load_session(session)
    left = state.get("cap_command") or 0
    if left:
        state["cap_command"] = left - 1
        settings.save_session(session, state)
    return bool(left)


# ---- the ``cap`` command ------------------------------------------------------------- #


def answering(session: str, folder: str) -> None:
    """Tell the ``cap`` command where it was typed, when a hook runs it in its own process."""
    os.environ.update(TOKENOPS_SESSION=session or "", TOKENOPS_PROJECT=folder or "")


def _project() -> str:
    names = ("TOKENOPS_PROJECT", "CLAUDE_PROJECT_DIR")
    return project_name(next((os.environ[n] for n in names if os.environ.get(n)), os.getcwd()))


def session_id() -> str:
    """The session a command was typed in, where the agent tells its commands, or ''."""
    names = ("TOKENOPS_SESSION", *surface.current().session_env)
    return next((os.environ[n] for n in names if os.environ.get(n)), "")


def change(
    words: list[str],
    config: dict,
    prompts: Callable[[int], list] = lambda _days: [],
    now: float | None = None,
) -> str:
    """``cap ...`` into ``config``: '' when done, else what is wrong. ``prompts(days)`` reads the
    agent's logs, for what was spent before a cap that spans sessions was set."""
    now = time.time() if now is None else now
    caps = [c for c in load(config) if not ended(c, now)] if words[0] != "off" else load(config)
    if words[0] == "off":
        if len(words) > 1:
            n = words[1]
            if not n.isdigit() or not 1 <= int(n) <= len(caps):
                return f"Use: cap off, or cap off <number> with a number from {command()} status"
            del caps[int(n) - 1]
        else:
            caps = []
    elif words[0].startswith("+"):
        usd = _dollars(words[0][1:])
        if not usd or len(words) > 1:
            return f"Use: cap +<dollars>, such as cap +5. {USAGE}"
        caps = _add(caps, usd, now)
    else:
        new = _parse(words, now)
        if isinstance(new, str):
            return new
        if shared(new) and new["per"] != "hours" and not new.get("from"):
            try:
                record_before(prompts(1 if new["per"] == "day" else 7), now)
            except Exception:  # noqa: BLE001 - the cap still counts from now on
                if os.environ.get("TOKENOPS_DEBUG"):
                    raise
        caps = [c for c in caps if _slot(c) != _slot(new)] + [new]
    config.pop("cap", None)
    config["caps"] = caps
    if not caps:
        del config["caps"]
    return ""


def _dollars(word: str) -> float:
    try:
        return _usd({"usd": word.lstrip("$")})
    except ValueError:
        return 0.0


def _slot(cap: dict) -> tuple:
    """Caps on the same thing over the same frame replace each other."""
    return cap.get("per", "session"), *(cap.get(k) or "" for k in ("model", "project", "session"))


def _add(caps: list[dict], usd: float, now: float) -> list[dict]:
    """``cap +5``: this session stops after $5 more, and no other cap stops it before that."""
    sid = session_id()
    caps = [c for c in caps if not (c.get("session") and c["session"] == sid)]
    out = []
    for c in caps:
        plus: dict = {"usd": usd, "from": now}
        if not shared(c) and sid:
            plus["session"] = sid
        out.append({**c, "plus": plus})
    if sid:
        out.append({"usd": usd, "per": "session", "from": now, "session": sid})
    elif not out:
        out.append({"usd": usd, "per": "session", "from": now})
    return out


def _parse(words: list[str], now: float) -> dict | str:
    usd = _dollars(words[0])
    if not usd:
        return f"Not a dollar amount: {words[0]}. {USAGE}"
    cap: dict = {"usd": usd, "per": "session"}
    rest = [w.lower() for w in words[1:]]
    while rest:
        word = rest.pop(0)
        if word in ("session", "day", "week"):
            cap["per"] = word
        elif re.fullmatch(r"\d+(\.\d+)?h", word) and float(word[:-1]) > 0:
            cap.update({"per": "hours", "hours": float(word[:-1]), "from": now})
        elif word == "now":
            cap["from"] = now
        elif word == "project":
            cap["project"] = _project()
        elif word == "model" and rest:
            cap["model"] = rest.pop(0)
        else:
            return f"Not understood: {word}. {USAGE}"
    if cap["per"] == "session" and cap.get("from") and session_id():
        cap["session"] = session_id()
    return cap
