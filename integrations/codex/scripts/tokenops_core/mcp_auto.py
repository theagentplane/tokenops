"""The ``mcp`` saver: switch off the MCP servers you never call or that never start.

``saver set mcp on`` turns it on; ``saver mcp`` shows what it did and would do, changing nothing;
``saver mcp restore <name>`` turns a server back on. While it is on, each session start
(``at_start``, from the plugin's hook):

1. looks at what TokenOps switched off before. A server you turned back on in the agent itself is
   left alone for ``mcp_store.SNOOZE_DAYS`` days, as with ``restore``;
2. switches off what the last scan found, after checking that no session called it since, and
   says so: in full the first time in a project, one line each after that;
3. starts a new scan in the background once a day (``scan``), because reading a week of logs can
   take longer than a hook may.

It takes effect from the next session. **Unused** is set up for at least ``unused_days`` (7) and
not called in them, in this project where the agent's switch is per project, else in any.
**Failing** is that the last 10 starts all failed (``mcp_failures``). In agents that send every tool
definition with every call, a server you do use is cut to the tools you called, where the agent
documents an allowlist.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import mcp_failures, mcp_store, mcp_switch, modes, overhead, settings, surface

UNUSED_DAYS = 7  # config.json: {"mcp": {"unused_days": 14}}
SCAN = "mcp-scan.json"
SCAN_EVERY = mcp_store.DAY
SCAN_KEPT = 7 * mcp_store.DAY  # an older scan is not acted on
SCAN_RUNS = 600  # a scan that started this long ago is taken to have died
APPLY_SECONDS = 5  # hooks may take 10
RECHECK_BYTES = 200_000_000  # more new log than this is left to the next scan

#: (since, project or '' for all) -> the agent's logs written since then
Logs = Callable[[float, str], list[str]]


@dataclass
class Found:
    """One server the saver would act on."""

    name: str
    file: str = ""
    aliases: tuple[str, ...] = ()
    reason: str = "unused"  # unused, failing or tools
    why: str = ""
    keep: list[str] = field(default_factory=list)  # tools: the ones to keep

    def names(self) -> list[str]:
        return [self.name, *self.aliases]

    def target(self, cwd: str) -> mcp_switch.Target | None:
        if self.reason == "tools":
            return mcp_switch.plan_tools(self.name, self.file, self.keep, cwd)
        return mcp_switch.plan(self.name, self.file, self.aliases, cwd)


def unused_days() -> int:
    chosen = settings.load_config().get("mcp")
    days = chosen.get("unused_days") if isinstance(chosen, dict) else None
    whole = isinstance(days, int) and not isinstance(days, bool) and days > 0
    return days if whole else UNUSED_DAYS  # type: ignore[return-value]


def _command() -> str:
    return surface.current().saver.rsplit(" ", 1)[0]


def _days(n: int) -> str:
    return f"{n} day{'s' if n != 1 else ''}"


# ---- what to switch off --------------------------------------------------------------------- #


def find(
    diagnose: Callable[[int, int], object], logs: Logs, cwd: str, seen: dict | None = None
) -> tuple[list[Found], dict[str, int]]:
    """(what the saver would act on, {server: days known} for unused ones set up too recently).
    ``seen``: when each server was first seen; servers new to it are added."""
    s = surface.current()
    if not s.mcp_switch and not s.mcp_off:
        return [], {}
    days, now = unused_days(), time.time()
    where = mcp_store.project(cwd)
    failing = _failing(cwd)
    if s.mcp_files:
        unused, servers = _configured(logs, cwd, where, now - days * mcp_store.DAY)
    else:
        d = diagnose(days, 0)
        servers = {}
        unused = [
            Found(u.name, "", tuple(u.aliases), why=f"not called in {_days(days)}")
            for u in getattr(d, "unused", [])
            if u.kind == "server"
        ]
    store = mcp_store.Store()

    def left(f: Found) -> bool:
        off = f.reason != "tools" and mcp_switch.already_off(f.name, f.file, f.aliases, cwd)
        return not off and not store.snoozed(where, f.names(), now)

    seen = settings.read_json(SCAN).get("seen", {}) if seen is None else seen
    for name in [*servers, *(f.name for f in unused)]:
        seen.setdefault(overhead.key(name), now)
    by_key = {overhead.same(f.name): f for f in failing}
    old_enough, new = _old_enough([f for f in unused if left(f)], seen, days, now)
    for f in old_enough:
        bad = by_key.get(overhead.same(f.name))
        if bad is None:
            by_key[overhead.same(f.name)] = f
        else:  # failing says more; both know names of the server
            bad.aliases = tuple(dict.fromkeys([*bad.aliases, f.name, *f.aliases]))
    found = list(by_key.values())
    if not s.mcp_deferred:
        gone = {f.name for f in [*found, *unused]}
        found += _tools(
            {n: p for n, p in servers.items() if n not in gone}, logs, cwd, where, seen, now
        )
    return [f for f in found if left(f)], new


def _configured(
    logs: Logs, cwd: str, where: str, since: float
) -> tuple[list[Found], dict[str, str]]:
    """The servers in the agent's config files that no log calls: in this project where the
    switch is per project, else in any."""
    s = surface.current()
    servers = overhead.configured(s.mcp_files, cwd)
    by_scope: dict[str, dict[str, str]] = {}
    for name, path in servers.items():
        by_scope.setdefault(mcp_switch.plan(name, path, (), cwd).scope, {})[name] = path
    out = []
    for scope, some in by_scope.items():
        only = where if scope == mcp_switch.PROJECT else ""
        here = " in this project" if only else ""
        why = f"not called{here} in {_days(unused_days())}"
        for name in overhead.never_called(some, logs(since, only), s.mcp_any):
            out.append(Found(name, some[name], why=why))
    return out, servers


def _tools(
    servers: dict[str, str], logs: Logs, cwd: str, where: str, seen: dict, now: float
) -> list[Found]:
    """Servers in use that an allowlist can cut to the tools you called."""
    out, days = [], unused_days()
    old, _ = _old_enough([Found(n, p) for n, p in servers.items()], seen, days, now)
    for f in old:
        inside = mcp_switch.scope_of(f.file, cwd) == mcp_switch.PROJECT
        calls = overhead.mcp_calls([f.name], logs(now - days * mcp_store.DAY, where * inside))
        keep = sorted(calls.get(f.name, {}))
        if any("..." in tool for tool in keep):
            continue  # a name the agent cut short cannot go in the list
        if mcp_switch.plan_tools(f.name, f.file, keep, cwd) is None:
            continue
        why = f"only {_n_tools(keep)} called in {_days(days)}"
        out.append(Found(f.name, f.file, reason="tools", why=why, keep=keep))
    return out


def _n_tools(keep: list[str]) -> str:
    return f"{len(keep)} tool{'s' if len(keep) != 1 else ''} ({', '.join(keep)})"


def failing(cwd: str) -> list[Found]:
    """Failing servers that are still on and that you did not turn back on lately."""
    bad = _failing(cwd)
    store = mcp_store.Store() if bad else None
    where = mcp_store.project(cwd)
    return [
        f
        for f in bad
        if store
        and not store.snoozed(where, f.names())
        and not mcp_switch.already_off(f.name, "", f.aliases, cwd)
    ]


def left_out(name: str, file: str, aliases: tuple[str, ...], cwd: str) -> bool:
    """Whether the doctor says nothing of an unused server: it is off, or you want it on."""
    if mcp_switch.already_off(name, file, aliases, cwd):
        return True
    return bool(mcp_store.Store().snoozed(mcp_store.project(cwd), [name, *aliases]))


def _failing(cwd: str) -> list[Found]:
    bad = mcp_failures.failing()
    if not bad:
        return []
    real = mcp_switch.claude_servers(cwd)  # the log folder's name has odd characters replaced
    out = []
    for f in bad:
        name = real.get(overhead.key(f.name), f.name)
        if f.name.startswith("claude-ai-") and name == f.name:
            name = "claude.ai " + f.name[len("claude-ai-") :].replace("-", " ")
        tool = re.sub(r"[^A-Za-z0-9_-]", "_", name)  # as its tools' names spell it
        why = f"its last {f.starts} starts failed: {f.why}"
        out.append(Found(name, "", (tool,) if tool != name else (), "failing", why))
    return out


def _old_enough(
    found: list[Found], seen: dict, days: int, now: float
) -> tuple[list[Found], dict[str, int]]:
    """Those known for ``days``, and the days each of the others is known: a server you added
    yesterday was not called in 7 days either. Known since the first of: its first logged start,
    its config file's last change, and the first scan that saw it."""
    old, new = [], {}
    for f in found:
        known = [seen.get(overhead.key(f.name), now)]
        try:
            known += [os.path.getmtime(f.file)] if f.file else []
        except OSError:
            pass
        started = mcp_failures.first_start(f.names())
        since = min([*known, *([started] if started else [])])
        if now - since >= days * mcp_store.DAY:
            old.append(f)
        else:
            new[f.name] = int((now - since) // mcp_store.DAY)
    return old, new


# ---- the scan ------------------------------------------------------------------------------- #


def scan(diagnose: Callable[[int, int], object], logs: Logs, cwd: str) -> None:
    """Find what to switch off and keep it for the next session start."""
    data = settings.read_json(SCAN)
    found, _ = find(diagnose, logs, cwd, data.setdefault("seen", {}))
    data.setdefault("projects", {})[_scan_key(cwd)] = {
        "at": time.time(),
        "found": [asdict(f) for f in found],
    }
    settings.write_json(SCAN, data)


def _scan_key(cwd: str) -> str:
    return os.path.normcase(os.path.abspath(cwd))


def _start_scan(cwd: str) -> None:
    """Run ``scan`` in its own process: the hook must not wait for it."""
    data = settings.read_json(SCAN)
    entry = data.setdefault("projects", {}).setdefault(_scan_key(cwd), {})
    if time.time() - entry.get("started", 0) < SCAN_RUNS:
        return
    entry["started"] = time.time()
    settings.write_json(SCAN, data)
    run_apart(["mcp", "scan"], cwd)


def run_apart(words: list[str], cwd: str) -> None:
    """Run ``tokenops saver <words>`` in its own process, which outlives the hook."""
    cli = Path(__file__).resolve().parent.parent / "tokenops_cli.py"
    if not cli.exists():
        return
    apart: dict = {"start_new_session": True}
    if sys.platform == "win32":
        apart = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    subprocess.Popen(
        [sys.executable, str(cli), "saver", *words],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        **apart,
    )


# ---- the session start ---------------------------------------------------------------------- #


def is_on() -> bool:
    config = settings.load_config()
    return bool(config.get("saver")) and modes.mode("mcp", config) == "on"


def at_start(cwd: str, logs: Logs, shown: bool = True) -> str:
    """What to tell the user at a session's start, or ''. ``shown=False``: this agent's hook has no
    way to say it, so the next ``saver`` or ``doctor`` command does (``waiting_note``)."""
    if not cwd or not os.path.isdir(cwd) or not is_on():
        return ""
    try:
        note = _at_start(cwd, logs)
    except (OSError, ValueError, KeyError, TypeError):  # never cost the session its other savers
        if os.environ.get("TOKENOPS_DEBUG"):
            raise
        return ""
    if note and not shown:
        store = mcp_store.Store()
        store.data.setdefault("untold", []).append(note)
        store.save()
        return ""
    return note


def _at_start(cwd: str, logs: Logs) -> str:
    where = mcp_store.project(cwd)
    notes = reconcile(where)
    data = settings.read_json(SCAN)
    entry = (data.get("projects") or {}).get(_scan_key(cwd)) or {}
    at, now = entry.get("at", 0), time.time()
    if entry.get("found") and now - at < SCAN_KEPT:
        found = [Found(**{**f, "aliases": tuple(f["aliases"])}) for f in entry["found"]]
        entry["found"] = []  # one try per scan
        settings.write_json(SCAN, data)
        notes += _switch(found, cwd, where, logs, at)
    if now - at >= SCAN_EVERY:
        _start_scan(cwd)
    return "\n".join(notes)


def reconcile(where: str) -> list[str]:
    """Take note of servers you turned back on in the agent itself: a line for each."""
    store = mcp_store.Store()
    lines, changed = [], False
    for scope, rec in store.off(where):
        now = mcp_switch.state(rec)
        if now in ("off", "unknown"):
            continue
        changed = True
        if now == "gone":
            store.drop(scope, rec)
            continue
        mcp_switch.undo(rec)  # a connector's other names
        store.back_on(scope, rec, "agent")
        lines.append(
            f"TokenOps saw that you turned {rec['label']} back on, and leaves it alone for "
            f"{_days(mcp_store.SNOOZE_DAYS)}."
        )
    if changed:
        store.save()
    return lines


def _called_since(f: Found, cwd: str, where: str, logs: Logs, since: float) -> bool:
    """Whether a session called the server after ``since`` (or there is too much to read)."""
    t = f.target(cwd)
    paths = logs(since, where if t and t.scope == mcp_switch.PROJECT else "")
    size = sum(len(p) if isinstance(p, overhead.Text) else os.path.getsize(p) for p in paths)
    if size > RECHECK_BYTES:
        return True
    s = surface.current()
    if s.mcp_files:
        return bool(paths) and f.name not in overhead.never_called({f.name: ""}, paths, s.mcp_any)
    names = {overhead.key(n) for n in f.names()}
    return any(overhead.called_in(p, names) for p in paths)


def _switch(found: list[Found], cwd: str, where: str, logs: Logs, since: float) -> list[str]:
    """Switch off what is still true, and say so."""
    store, done = mcp_store.Store(), []
    still_failing = {overhead.same(f.name) for f in _failing(cwd)}
    stop = time.monotonic() + APPLY_SECONDS
    for f in found:
        if time.monotonic() > stop:
            break  # the next scan finds the rest
        if store.snoozed(where, f.names()):
            continue
        if f.reason == "failing" and overhead.same(f.name) not in still_failing:
            continue
        if f.reason == "unused" and _called_since(f, cwd, where, logs, since):
            continue
        t = f.target(cwd)
        if t is None or t.manual:
            continue
        rec = mcp_switch.off(t)
        if isinstance(rec, str):
            continue
        rec.update(
            server=f.name,
            pick=t.pick,
            label=t.label,
            aliases=list(f.aliases),
            reason=f.reason,
            why=f.why,
            scope=t.scope,
            at=time.time(),
        )
        store.add(where if t.scope == mcp_switch.PROJECT else mcp_store.GLOBAL, rec)
        store.save()  # after each: a hook that is cut short must not forget what it did
        done.append(rec)
    if not done:
        return []
    lines = _first_notice(done) if store.first_time(where) else [_line(rec) for rec in done]
    store.save()
    return lines


def _where(rec: dict) -> str:
    return "this project" if rec["scope"] == mcp_switch.PROJECT else "every project"


def _quote(name: str) -> str:
    return f'"{name}"' if " " in name else name


def _first_notice(done: list[dict]) -> list[str]:
    n = len(done)
    lines = [
        f"TokenOps changed {n} MCP server{'s' if n != 1 else ''} to save tokens, from your next "
        "session on:"
    ]
    for rec in done:
        what = "kept only the tools you use" if rec["reason"] == "tools" else "switched off"
        lines.append(f"  - {rec['label']}: {what} in {_where(rec)}, {rec['why']}")
    lines += [
        f"Undo one: {_command()} mcp restore {_quote(done[0]['pick'])} (or all). TokenOps then "
        f"leaves it alone for {_days(mcp_store.SNOOZE_DAYS)}.",
        f"Stop this: {_command()} set mcp off",
    ]
    return lines


def _line(rec: dict) -> str:
    what = "kept only the used tools of" if rec["reason"] == "tools" else "switched off"
    return (
        f"TokenOps {what} MCP server {rec['label']} from your next session: {rec['why']}. "
        f"Undo: {_command()} mcp restore {_quote(rec['pick'])}"
    )


def waiting_note() -> str:
    """What a session start could not show (``at_start``), once."""
    if not (settings.data_dir() / mcp_store.FILE).exists():
        return ""
    store = mcp_store.Store()
    notes = store.data.pop("untold", [])
    if notes:
        store.save()
    return "\n".join(notes)


# ---- the commands --------------------------------------------------------------------------- #


def command(
    words: list[str], diagnose: Callable[[int, int], object], logs: Logs, cwd: str = ""
) -> str:
    """``saver mcp``, ``saver mcp restore <name>|all`` and the background ``saver mcp scan``."""
    s = surface.current()
    cwd = cwd or os.getcwd()
    if not s.mcp_switch and not s.mcp_off:
        return f"{s.name} has no MCP servers, so there is nothing to switch off."
    if words[:1] == ["restore"]:
        return restore(words[1:], cwd)
    if words == ["scan"]:
        scan(diagnose, logs, cwd)
        return ""
    if words:
        return f"Use: {_command()} mcp, or {_command()} mcp restore <name>|all"
    return status(diagnose, logs, cwd)


def status(diagnose: Callable[[int, int], object], logs: Logs, cwd: str) -> str:
    """What the saver did and would do. Changes no agent setting."""
    s, cmd = surface.current(), _command()
    where = mcp_store.project(cwd)
    lines = [*reconcile(where)]
    can = bool(s.mcp_switch)
    if not can:
        lines.append(f"TokenOps can only report MCP servers in {s.name}: {s.mcp_off}.")
    elif is_on():
        lines.append("The mcp saver is on: it does the below at the start of a session.")
    elif modes.mode("mcp") == "on":
        lines.append(f"The mcp saver is on, but saver mode is off. Turn it on with {s.saver}")
    else:
        lines.append(f"The mcp saver is off. Turn it on with {cmd} set mcp on")
    d = diagnose(unused_days(), 0)
    found, new = find(lambda _days, _top: d, logs, cwd)
    lines += ["", "Would switch off (nothing changed yet):" if can else "Not used:"]
    for f in found:
        t = f.target(cwd)
        if t is None:
            continue
        what = "keep only the tools you use" if f.reason == "tools" else ""
        lines.append(f"  - {t.label}: {what + ', ' if what else ''}{f.why}")
        if t.manual:
            lines.append(f"      by hand: {t.manual}")
        else:
            every = "this project" if t.scope == mcp_switch.PROJECT else "every project"
            lines.append(f"      {t.change} in {t.file} ({every})")
    if not found:
        lines.append("  nothing")
    if new:
        lines += ["", f"Not called, but set up less than {_days(unused_days())} ago:"]
        lines += [f"  - {name}" for name in sorted(new)]
    store = mcp_store.Store()
    off = store.off(where)
    if off:
        lines += ["", "Switched off by TokenOps:"]
        for _, rec in off:
            on = time.strftime("%Y-%m-%d", time.localtime(rec["at"]))
            what = "cut to the tools you use" if rec["reason"] == "tools" else "off"
            lines.append(f"  - {rec['label']}: {what} since {on} in {_where(rec)}, {rec['why']}")
        lines.append(f"  Turn one back on: {cmd} mcp restore {_quote(off[0][1]['pick'])} (or all)")
    alone = store.left_alone(where)
    if alone:
        lines += ["", "Left alone because you turned it back on:"]
        for label, until in sorted(alone.items()):
            lines.append(f"  - {label}: until {time.strftime('%Y-%m-%d', time.localtime(until))}")
    calls = getattr(d, "mcp_tools", {})
    if calls:
        lines += ["", f"MCP tools called in the last {_days(unused_days())}:"]
        for name, c in calls.items():
            shown = f"connector {name[:8]}" if overhead.ID.fullmatch(name) else name
            lines.append(f"  - {shown}: {overhead.tool_counts(c)}")
    lines += ["", *_about()]
    return "\n".join(lines)


def _about() -> list[str]:
    s = surface.current()
    out = [f"Unused means no call in {_days(unused_days())}. Changes apply from the next session."]
    if s.slug == "claude-code":
        out.append(
            f"Failing means the last {mcp_failures.STARTS} starts failed. A server that is off no "
            "longer shows in /mcp. Connectors the Claude desktop app adds to its own sessions may "
            "still load there. Claude Code may say that a server that is off is blocked by enterprise "
            "policy: that is its wording for this list, not a policy of your company."
        )
    else:
        out.append(f"{s.name}'s logs do not say when a server fails to start, so that is not seen.")
    return out


def restore(names: list[str], cwd: str) -> str:
    """Turn servers back on, and leave them alone for a while."""
    s, cmd = surface.current(), _command()
    store = mcp_store.Store()
    off = store.off(mcp_store.project(cwd))
    if not off:
        return f"TokenOps has not switched off any MCP server in {s.name} for this project."
    listed = ", ".join(sorted({_quote(rec["pick"]) for _, rec in off}))
    if not names:
        return f"Say which: {cmd} mcp restore <name>|all. Switched off: {listed}"
    want = {n.strip(",").lower() for n in names}
    want.add(" ".join(names).lower())  # a name with a space, not quoted
    chosen = [
        (scope, rec)
        for scope, rec in off
        if want & {"all", rec["server"].lower(), rec["pick"].lower()}
    ]
    if not chosen:
        return f"TokenOps did not switch off {' '.join(names)}. Switched off: {listed}"
    back, lines = [], []
    for scope, rec in reversed(chosen):
        try:
            why = mcp_switch.undo(rec)
        except OSError as e:
            why = f"could not be written ({e.strerror or e})"
        if why and why != mcp_switch.ON_ALREADY:
            lines.append(f"  - {rec['label']}: not changed, {rec['file']} {why}")
            continue
        store.back_on(scope, rec, "restore")
        store.save()
        back.append(rec["label"])
    if not back:
        return "\n".join(["Nothing turned back on:", *lines])
    names_back = "; ".join(sorted(set(back)))
    return "\n".join(
        [
            f"Turned back on: {names_back}. It takes effect from your next session, and TokenOps "
            f"leaves {'it' if len(set(back)) == 1 else 'them'} alone for "
            f"{_days(mcp_store.SNOOZE_DAYS)}.",
            *lines,
        ]
    )


def still_off(cwd: str) -> str:
    """For ``saver off`` and ``set mcp off``: what stays off, or ''."""
    if not (settings.data_dir() / mcp_store.FILE).exists():
        return ""
    n = len({rec["server"] for _, rec in mcp_store.Store().off(mcp_store.project(cwd))})
    if not n:
        return ""
    servers = "1 MCP server stays" if n == 1 else f"{n} MCP servers stay"
    return f"{servers} off. Turn them back on with {_command()} mcp restore all"
