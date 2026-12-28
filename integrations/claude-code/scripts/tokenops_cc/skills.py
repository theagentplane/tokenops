"""The ``skills`` saver: list the skills you never use by name only.

Claude Code sends every skill's description with every call. ``saver set skills on`` sets the unused
ones to ``"name-only"`` in ``skillOverrides``, a documented setting in ``~/.claude/settings.json``:
Claude still sees the name, and you and Claude can still run the skill (ADR 0030).

**Unused** is not run by you or Claude in ``DAYS`` days of logs, and listed for at least
``KNOWN_DAYS``. At a session's start (``at_start``) the saver

1. gives a skill its description back once it was used, and leaves alone for
   ``mcp_store.SNOOZE_DAYS`` days one whose setting you changed yourself;
2. shortens what the last scan found, unless it was used since, and says so;
3. starts the next scan in the background, once a day: a month of logs takes longer than a hook may.

The logs of every project on this machine count, because the setting applies to all of them. A
project's own skills keep their descriptions: one you rarely open looks unused. A setting you made
is never changed. Skills of marketplace plugins do not follow ``skillOverrides``,
so they are left to ``/plugin``.
"""

from __future__ import annotations

import functools
import glob
import json
import os
import re
import time
from dataclasses import dataclass, field

from tokenops_core import mcp_auto, mcp_store, mcp_switch, modes, overhead, settings
from tokenops_core.sessions import epoch

DAYS = 30  # Claude Code keeps about this much history
KNOWN_DAYS = 14
FILE = "skills.json"
KEY, VALUE = "skillOverrides", "name-only"
DAY = mcp_store.DAY
SCAN_KEPT = 7 * DAY
RECHECK_BYTES = 200_000_000  # more new log than this is left to the next scan
SAVER = "/tokenops:saver"
ACCOUNT = "anthropic-skills:"  # skills synced from claude.ai
_COMMAND = re.compile(r"<command-name>/?([^<\s]+)</command-name>")


@dataclass
class Seen:
    """What the logs say about skills."""

    first: dict[str, float] = field(default_factory=dict)  # listed with a description since
    chars: dict[str, int] = field(default_factory=dict)  # its line in the newest listing
    alias: dict[str, str] = field(default_factory=dict)  # listed as "name (alias): description"
    used: set[str] = field(default_factory=set)
    project: set[str] = field(default_factory=set)  # kept in a project's own .claude folder

    def was_used(self, name: str) -> bool:
        names = {name.lower(), name.lower().split(":")[-1], self.alias.get(name, name).lower()}
        return bool(names & self.used)


def _logs(since: float) -> list[str]:
    """Transcripts written since ``since``, subagents' included."""
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    root = os.path.join(home, "projects", "*")
    paths = glob.glob(os.path.join(root, "*.jsonl"))
    paths += glob.glob(os.path.join(root, "*", "subagents", "**", "*.jsonl"), recursive=True)
    return overhead.written_since(paths, since)


def read(paths: list[str], since: float) -> Seen:
    """What was listed and used since ``since``. A log touched since then can start long before."""
    seen = Seen()
    newest: dict[str, float] = {}
    for path in paths:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for raw in f:
                if not any(w in raw for w in ('"skill_listing"', '"Skill"', "<command-name>")):
                    continue
                try:
                    _line(json.loads(raw), seen, newest, since)
                except (ValueError, AttributeError, TypeError):
                    continue
    return seen


def _line(o: dict, seen: Seen, newest: dict[str, float], since: float) -> None:
    a = o.get("attachment")
    if isinstance(a, dict) and a.get("type") == "skill_listing":
        at = epoch(o.get("timestamp")) or 0.0
        seen.project |= _project_skills(str(o.get("cwd") or ""))
        lines = str(a.get("content") or "").splitlines()
        for name in a.get("names") or []:
            described = re.compile(rf"- {re.escape(name)}(?: \(([^)]+)\))?: ")
            line, found = next(((x, m) for x in lines if (m := described.match(x))), ("", None))
            if found:
                seen.first[name] = min(at, seen.first.get(name, at))
                if found[1]:
                    seen.alias[name] = found[1]
            if at >= max(since, newest.get(name, 0.0)):
                newest[name] = at
                seen.chars[name] = max(0, len(line) - len(f"- {name}"))
        return
    if (epoch(o.get("timestamp")) or since) < since:
        return
    content = (o.get("message") or {}).get("content")
    if o.get("type") == "user":
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        typed = [b.get("text") or "" for b in blocks if b.get("type") == "text"]  # not tool output
        found = _COMMAND.findall("\n".join(typed))
    else:
        found = [
            str((b.get("input") or {}).get("skill") or "")
            for b in (content if isinstance(content, list) else [])
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Skill"
        ]
    for name in found:
        # an account's or plugin's skill may be run without its prefix
        seen.used |= {name.lower(), name.lower().split(":")[-1]}


@functools.cache
def _project_skills(cwd: str) -> frozenset[str]:
    """Skills and commands in the ``.claude`` of ``cwd`` and the folders above it, up to home."""
    names: set[str] = set()
    home, folder = os.path.realpath(os.path.expanduser("~")), os.path.realpath(cwd) if cwd else ""
    while folder and folder != home:
        base = os.path.join(folder, ".claude")
        names |= {
            os.path.basename(os.path.dirname(p))
            for p in glob.glob(os.path.join(glob.escape(base), "skills", "*", "SKILL.md"))
        }
        names |= {
            os.path.splitext(os.path.basename(p))[0]
            for p in glob.glob(
                os.path.join(glob.escape(base), "commands", "**", "*.md"), recursive=True
            )
        }
        folder = "" if os.path.dirname(folder) == folder else os.path.dirname(folder)
    return frozenset(names)


def follows_setting(name: str) -> bool:
    """Whether ``skillOverrides`` applies: to an account's skill, but not a plugin's."""
    return ":" not in name.removeprefix(ACCOUNT)


def find(seen: Seen, now: float) -> list[dict]:
    """Skills to list by name only, longest description first."""
    theirs, snooze = _overrides(), _state()["snooze"]
    out = [
        {"name": name, "chars": seen.chars.get(name, 0)}
        for name, first in seen.first.items()
        if seen.chars.get(name)
        and now - first >= KNOWN_DAYS * DAY
        and not seen.was_used(name)
        and follows_setting(name)
        and name not in seen.project
        and not _set_by_user(name, theirs)
        and snooze.get(name, 0) <= now
    ]
    return sorted(out, key=lambda f: (-f["chars"], f["name"]))


def _set_by_user(name: str, theirs: dict) -> bool:
    """An account's skill also follows its bare name."""
    return name in theirs or name.removeprefix(ACCOUNT) in theirs


def _overrides() -> dict:
    found = (mcp_switch.read_json(mcp_switch.claude_settings()) or {}).get(KEY)
    return found if isinstance(found, dict) else {}


def _state() -> dict:
    data = settings.read_json(FILE)
    data = data if isinstance(data, dict) else {}
    for key in ("short", "snooze", "scan"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def _save(state: dict) -> None:
    settings.write_json(FILE, state)


def is_on() -> bool:
    config = settings.load_config()
    return bool(config.get("saver")) and modes.mode("skills", config) == "on"


# ---- the session start ---------------------------------------------------------------------- #


def at_start(cwd: str) -> str:
    """What to tell the user at a session's start, or ''."""
    if not is_on():
        return ""
    try:
        return "\n".join(_at_start(cwd))
    except (OSError, ValueError, KeyError, TypeError):  # never cost the session its other savers
        if os.environ.get("TOKENOPS_DEBUG"):
            raise
        return ""


def _at_start(cwd: str) -> list[str]:
    state, now = _state(), time.time()
    scan = state["scan"]
    at = scan.get("at", 0)
    notes: list[str] = []
    since = _since(at)
    if since is not None and (state["short"] or scan.get("found")):
        notes += _reconcile(state, since, now)
        found = scan.pop("found", [])
        if now - at < SCAN_KEPT:
            notes += _shorten(state, [f for f in found if not since.was_used(f["name"])], now)
        _save(state)
    if now - at >= DAY and now - scan.get("started", 0) >= mcp_auto.SCAN_RUNS:
        scan["started"] = now
        _save(state)
        mcp_auto.run_apart(["skills", "scan"], cwd)
    return notes


def _since(at: float) -> Seen | None:
    """What the logs written since the last scan say; None when that is too much to read now."""
    paths = _logs(at)
    if at and sum(os.path.getsize(p) for p in paths) <= RECHECK_BYTES:
        return read(paths, at)
    return None


def _reconcile(state: dict, seen: Seen, now: float) -> list[str]:
    """Give used skills their description back; let go of settings you changed."""
    back = []
    used = set(state["scan"].pop("used", []))
    for name, rec in list(state["short"].items()):
        if mcp_switch.state(rec) not in ("off", "unknown"):
            del state["short"][name]
            state["snooze"][name] = now + mcp_store.SNOOZE_DAYS * DAY
        elif (seen.was_used(name) or name in used) and _undo(state, name) == "":
            back.append(name)
    if not back:
        return []
    return [f"TokenOps lists {_names(back)} with a description again, because you used it."]


def _shorten(state: dict, found: list[dict], now: float) -> list[str]:
    path, theirs, done = mcp_switch.claude_settings(), _overrides(), []
    for f in found:
        name = f["name"]
        if (
            _set_by_user(name, theirs)
            or name in state["short"]
            or state["snooze"].get(name, 0) > now
        ):
            continue
        edit = {"op": "set", "path": [KEY, name], "value": VALUE, "file": path}
        rec = mcp_switch.off(mcp_switch.Target(name, path, edit=edit), backup=not done)
        if isinstance(rec, str):
            break  # the file cannot be edited: the same for every skill
        state["short"][name] = {**rec, "at": now, "chars": f["chars"]}
        done.append(f)
    if not done:
        return []
    # whichever goes last removes the key or file TokenOps made
    records = state["short"].values()
    created = max(r["created"] for r in records)
    new_file = any(r["new_file"] for r in records)
    for r in records:
        r.update(created=created, new_file=new_file)
    tokens = overhead.tokens(sum(f["chars"] for f in done))
    return [
        f"TokenOps now lists {_n(len(done))} you have not used in {DAYS} days by name only: about "
        f"{tokens:,} fewer tokens in every call, from your next session on. You and Claude can "
        "still run them, and one you use gets its description back. "
        f"See them: {SAVER} skills. Undo: {SAVER} skills restore all"
    ]


def _undo(state: dict, name: str) -> str:
    """'' when the skill's setting is gone, else why not."""
    try:
        why = mcp_switch.undo(state["short"][name])
    except OSError as e:
        return f"settings.json could not be written ({e.strerror or e})"
    if why and why != mcp_switch.ON_ALREADY:
        return f"settings.json {why}"
    del state["short"][name]
    return ""


# ---- the commands --------------------------------------------------------------------------- #


def scan() -> None:
    """Find what to shorten and keep it for the next session start."""
    now = time.time()
    seen = read(_logs(now - DAYS * DAY), now - DAYS * DAY)
    state = _state()  # read after the logs: a session may have started meanwhile
    state["scan"] = {
        "at": now,
        "found": find(seen, now),
        "used": [n for n in state["short"] if seen.was_used(n)],
    }
    _save(state)


def command(words: list[str]) -> str:
    """``saver skills``, ``saver skills restore <name>|all`` and the background ``scan``."""
    if words == ["scan"]:
        scan()
        return ""
    if words[:1] == ["restore"]:
        return restore(words[1:])
    if words:
        return f"Use: {SAVER} skills, or {SAVER} skills restore <name>|all"
    return status()


def status() -> str:
    """What the saver did and would do. Changes no setting."""
    now = time.time()
    seen, state = read(_logs(now - DAYS * DAY), now - DAYS * DAY), _state()
    found = find(seen, now)
    if is_on():
        lines = ["The skills saver is on: it does the below at the start of a session."]
    else:
        lines = [f"The skills saver is off. Turn it on with {SAVER} set skills on"]
    tokens = overhead.tokens(sum(f["chars"] for f in found))
    lines += ["", "Would list by name only (nothing changed yet):"]
    if found:
        lines.append(f"  {_n(len(found))}, about {tokens:,} tokens in every call")
        lines += [f"  - {f['name']}: ~{overhead.tokens(f['chars']):,} tokens" for f in found]
    else:
        lines.append("  nothing")
    if state["short"]:
        tokens = overhead.tokens(sum(r["chars"] for r in state["short"].values()))
        lines += ["", f"Listed by name only by TokenOps, about {tokens:,} fewer tokens a call:"]
        lines += [f"  - {name}" for name in sorted(state["short"])]
        lines.append(f"  Give one its description back: {SAVER} skills restore <name> (or all)")
    plugins = [n for n in seen.first if not follows_setting(n) and seen.chars.get(n)]
    idle = [n for n in plugins if not seen.was_used(n)]
    if idle:
        tokens = overhead.tokens(sum(seen.chars[n] for n in idle))
        lines += [
            "",
            f"Not used either, but this setting does not reach plugin skills: "
            f"{_n(len(idle))}, about {tokens:,} tokens a call. Turn off what you don't need in "
            "/plugin:",
            f"  {_names(sorted(idle, key=lambda n: -seen.chars[n]))}",
        ]
    lines += [
        "",
        f"Unused means not run by you or Claude in {DAYS} days, and listed for at least "
        f"{KNOWN_DAYS}. A skill listed by name only still works, and gets its description back "
        "once it is used.",
    ]
    return "\n".join(lines)


def restore(names: list[str]) -> str:
    state = _state()
    if not state["short"]:
        return "TokenOps has not shortened any skill."
    want = {n.strip(",/").lower() for n in names}
    chosen = [
        n
        for n in state["short"]
        if "all" in want or {n.lower(), n.lower().removeprefix(ACCOUNT)} & want
    ]
    if not chosen:
        return f"Say which: {SAVER} skills restore <name>|all. Shortened: " + ", ".join(
            sorted(state["short"])
        )
    lines, back = [], []
    for name in chosen:
        why = _undo(state, name)
        if why:
            lines.append(f"  - {name}: not changed, {why}")
            continue
        state["snooze"][name] = time.time() + mcp_store.SNOOZE_DAYS * DAY
        back.append(name)
    _save(state)
    if back:
        lines.insert(
            0,
            f"Listed with a description again from your next session: {', '.join(back)}. TokenOps "
            f"leaves {'it' if len(back) == 1 else 'them'} alone for {mcp_store.SNOOZE_DAYS} days.",
        )
    return "\n".join(lines)


def still_short() -> str:
    """For ``saver off`` and ``set skills off``: what stays shortened, or ''."""
    n = len(_state()["short"])
    if not n:
        return ""
    return f"{_n(n)} still listed by name only. Undo with {SAVER} skills restore all"


def _n(n: int) -> str:
    return f"{n} skill{'s' if n != 1 else ''}"


def _names(names: list[str]) -> str:
    more = len(names) - 8
    return ", ".join(names[:8]) + (f" and {more} more" if more > 0 else "")
