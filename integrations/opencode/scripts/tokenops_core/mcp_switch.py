"""Turn off the MCP servers you never call, and turn them back on (``saver mcp-off``, ``mcp-on``).

The doctor names MCP servers that are set up but were not called in the period (``overhead``).
This module acts on that list, never on its own:

* ``saver mcp-off [days]`` shows the servers and exactly what would change (a dry run).
* ``saver mcp-off [days] apply <name>... | all`` turns the ones you pick off.
* ``saver mcp-on [<name>... | all]`` lists what TokenOps turned off, or turns it back on.

Each agent is switched the way its own ``/mcp`` toggle or ``mcp disable`` command does it
(``Surface.mcp_switch``), so the agent shows the server as disabled and its own toggle turns it
back on. Every change is written to ``mcp-off.json`` in the data folder, with the value it
replaced, and a copy of each file is kept before its first change. ``mcp-on`` undoes only what
TokenOps changed, so later edits of yours stay. Changes apply from the next session: tools an agent
already loaded stay in the running one.

Claude Code rewrites ``~/.claude.json`` while it runs, so that file is changed only while no Claude
Code process runs; from inside Claude Code the dry run prints the command to run once it is closed.
A JSON file with comments is not rewritten (its comments would be lost): the server is listed with
the step to do by hand.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import overhead, settings, surface

DAYS = 30  # the default period: a server you have not called in a month
PER_PROJECT = (
    "Claude Code keeps this per project: projects you open later load these servers again; "
    "run mcp-off again there."
)
_MISSING = {"__missing__": True}  # a value that was not there before TokenOps set it


@dataclass
class Target:
    """One server and how it would be turned off."""

    name: str  # as the doctor names it, and as the user types it
    file: str = ""  # the file TokenOps changes ('' when it cannot)
    change: str = ""  # what changes in it, for the dry run
    manual: str = ""  # when TokenOps cannot: the step to do by hand
    aliases: tuple[str, ...] = ()  # its other names in the logs (``overhead.Unused.aliases``)
    writes: list[str] = field(default_factory=list)  # Claude Code: the names TokenOps writes

    @property
    def pick(self) -> str:
        """What the user types: the name, or the first 8 characters of a connector's id."""
        return self.name[:8] if overhead.ID.fullmatch(self.name) else self.name

    @property
    def label(self) -> str:
        """How it is listed: a connector's id says nothing alone, so it never stands alone."""
        if overhead.ID.fullmatch(self.name):
            return f"connector {self.pick}, name not in your logs"
        ids = [a[:8] for a in self.aliases if overhead.ID.fullmatch(a)]
        return f"{self.name} (connector {', '.join(ids)})" if ids else self.name


# ---- files -------------------------------------------------------------------------------- #


def _home(*parts: str) -> str:
    return os.path.join(os.path.expanduser("~"), *parts)


def claude_json() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return os.path.join(base, ".claude.json") if base else _home(".claude.json")


def gemini_dir() -> str:
    return os.path.join(os.environ.get("GEMINI_CLI_HOME") or os.path.expanduser("~"), ".gemini")


def _read_json(path: str) -> dict | None:
    """The file as a dict; {} when it does not exist; None when TokenOps must not rewrite it
    (comments, or not a JSON object)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tokenops-tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def _write_json(path: str, data: dict) -> None:
    _write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _backup(path: str) -> str:
    """Copy ``path`` into the data folder before TokenOps first changes it in this run."""
    if not os.path.exists(path):
        return ""
    folder = settings.data_dir() / "mcp-backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = f"{stamp}-{os.path.basename(path).lstrip('.')}"
    dest, n = folder / base, 1
    while dest.exists():
        n += 1
        dest = folder / f"{base}.{n}"
    shutil.copy2(path, dest)
    return str(dest)


def _state_path() -> str:
    return str(settings.data_dir() / "mcp-off.json")


def _state() -> list[dict]:
    data = _read_json(_state_path()) or {}
    off = data.get("off")
    return off if isinstance(off, list) else []


def _save_state(off: list[dict]) -> None:
    _write_json(_state_path(), {"off": off})


# ---- the edits, one per agent ------------------------------------------------------------- #
#
# Each switch takes a server and the file the doctor found it in, and returns a record of what
# it changed (``undo`` reverses it) or a reason it cannot. A record holds ``file``, ``path`` (the
# keys down to the value it set) and ``prev`` (what was there, or ``_MISSING``).


def _dig(data: dict, path: list[str], create: bool) -> dict | None:
    for part in path:
        nxt = data.get(part)
        if not isinstance(nxt, dict):
            if not create or nxt is not None:
                return None
            nxt = data[part] = {}
        data = nxt
    return data


def _set_value(path: str, keys: list[str], value: object) -> dict | str:
    """Set ``keys`` (the last one is the field) to ``value`` in a JSON file."""
    data = _read_json(path)
    if data is None:
        return "has comments or is not plain JSON"
    parent = _dig(data, keys[:-1], create=True)
    if parent is None:
        return "is not laid out as expected"
    prev = parent.get(keys[-1], _MISSING)
    if prev == value:
        return "already off"
    parent[keys[-1]] = value
    _write_json(path, data)
    return {"file": path, "path": keys, "prev": prev, "op": "set"}


def _list_add(path: str, keys: list[str], item: str) -> dict | str:
    """Add ``item`` to the list at ``keys`` in a JSON file."""
    data = _read_json(path)
    if data is None:
        return "has comments or is not plain JSON"
    created = _new_keys(data, keys)
    parent = _dig(data, keys[:-1], create=True)
    if parent is None:
        return "is not laid out as expected"
    items = parent.get(keys[-1], [])
    if not isinstance(items, list):
        return "is not laid out as expected"
    if item in items:
        return "already off"
    parent[keys[-1]] = [*items, item]
    _write_json(path, data)
    return {"file": path, "path": keys, "item": item, "op": "add", "created": created}


def _new_keys(data: dict, keys: list[str]) -> int:
    """How many of ``keys``, from the end, do not exist yet (TokenOps creates them)."""
    for i, part in enumerate(keys):
        if not isinstance(data, dict) or part not in data:
            return len(keys) - i
        data = data[part]
    return 0


def _prune(data: dict, keys: list[str], created: int) -> None:
    """Remove the ``created`` keys TokenOps added, deepest first, while they are empty."""
    for depth in range(len(keys), len(keys) - created, -1):
        parent = _dig(data, keys[: depth - 1], create=False)
        if parent is None or parent.get(keys[depth - 1]) not in ([], {}):
            return
        del parent[keys[depth - 1]]


def _list_remove(path: str, keys: list[str], item: str, created: int = 0) -> dict | str:
    data = _read_json(path)
    if data is None:
        return "has comments or is not plain JSON"
    parent = _dig(data, keys[:-1], create=False)
    items = parent.get(keys[-1]) if parent else None
    if not isinstance(items, list) or item not in items:
        return "already off"
    parent[keys[-1]] = [x for x in items if x != item]  # type: ignore[index]
    _prune(data, keys, created)
    _write_json(path, data)
    return {"file": path, "path": keys, "item": item, "op": "remove"}


_TOML_TABLE = re.compile(r"^\s*\[mcp_servers\.(\"[^\"]+\"|[A-Za-z0-9_-]+)\]\s*(#.*)?$")
_TOML_ENABLED = re.compile(r"^\s*enabled\s*=")


def _toml_table(lines: list[str], name: str) -> tuple[int, int] | None:
    """The header line and the end (exclusive) of ``[mcp_servers.<name>]``."""
    start = None
    for i, line in enumerate(lines):
        m = _TOML_TABLE.match(line)
        if start is None:
            if m and m[1].strip('"') == name:
                start = i
        elif line.lstrip().startswith("["):
            return start, i
    return (start, len(lines)) if start is not None else None


def _codex_off(path: str, name: str) -> dict | str:
    """``enabled = false`` in the server's ``[mcp_servers.<name>]`` table."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
    except OSError:
        return "cannot be read"
    span = _toml_table(lines, name)
    if span is None:
        return f"has no [mcp_servers.{name}] table"
    start, end = span
    nl = "\r\n" if lines[start].endswith("\r\n") else "\n"
    for i in range(start + 1, end):
        if _TOML_ENABLED.match(lines[i]):
            if re.match(r"^\s*enabled\s*=\s*false\b", lines[i]):
                return "already off"
            prev = lines[i]
            lines[i] = f"enabled = false{nl}"
            break
    else:
        prev = None
        lines.insert(start + 1, f"enabled = false{nl}")
    _write_text(path, "".join(lines))
    return {"file": path, "server": name, "prev": prev, "op": "toml"}


def _codex_on(rec: dict) -> str:
    path, name = rec["file"], rec["server"]
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
    except OSError:
        return "cannot be read"
    span = _toml_table(lines, name)
    if span is None:
        return "no longer has the server"
    start, end = span
    for i in range(start + 1, end):
        if re.match(r"^\s*enabled\s*=\s*false\b", lines[i]):
            if rec.get("prev"):
                lines[i] = rec["prev"]
            else:
                del lines[i]
            _write_text(path, "".join(lines))
            return ""
    return "already on"


def _undo(rec: dict) -> str:
    """Reverse one record: '' when done, else why not."""
    op = rec.get("op")
    if op == "toml":
        return _codex_on(rec)
    if op == "projects":
        return _claude_on(rec)
    path, keys = rec["file"], rec["path"]
    if op == "add":
        r = _list_remove(path, keys, rec["item"], rec.get("created", 0))
        return "" if isinstance(r, dict) else ("already on" if r == "already off" else r)
    if op == "remove":
        r = _list_add(path, keys, rec["item"])
        return "" if isinstance(r, dict) else ("already on" if r == "already off" else r)
    data = _read_json(path)
    if data is None:
        return "has comments or is not plain JSON"
    parent = _dig(data, keys[:-1], create=False)
    if parent is None:
        return "no longer has the server"
    if rec["prev"] == _MISSING:
        parent.pop(keys[-1], None)
    else:
        parent[keys[-1]] = rec["prev"]
    _write_json(path, data)
    return ""


def _claude_name(name: str) -> str:
    """The name ``/mcp`` saves: tool prefixes spell claude.ai connectors ``claude_ai_Gmail``."""
    if name.startswith("claude_ai_"):
        return "claude.ai " + name[len("claude_ai_") :].replace("_", " ")
    return name


def _claude_names(name: str, aliases: tuple[str, ...]) -> list[str]:
    """Every name Claude Code may know the server by. A connector is ``claude.ai Gmail`` in the
    terminal and an id in the desktop app, while the doctor shows both as ``Gmail``; the toggle
    matches the exact name, and one that matches nothing does no harm."""
    names = [name, *aliases]
    return list(dict.fromkeys([*names, *map(_claude_name, names)]))


def _claude_off(names: list[str]) -> list[dict] | str:
    """In every project ``~/.claude.json`` knows, for every name of the server: take it out of
    ``enabledMcpServers`` (servers that are off unless turned on, such as computer-use) or add it
    to ``disabledMcpServers``, as the ``/mcp`` toggle does. One record holds all the edits."""
    path = claude_json()
    data = _read_json(path)
    if data is None:
        return "has comments or is not plain JSON"
    projects = data.get("projects")
    if not isinstance(projects, dict) or not projects:
        return "lists no projects yet"
    edits: list[dict] = []
    for project, name in ((p, n) for p in projects for n in names):
        entry = projects[project]
        if not isinstance(entry, dict):
            continue
        on = entry.get("enabledMcpServers")
        if isinstance(on, list) and name in on:
            entry["enabledMcpServers"] = [x for x in on if x != name]
            keys = ["projects", project, "enabledMcpServers"]
            edits.append({"path": keys, "op": "remove", "item": name})
            continue
        off = entry.get("disabledMcpServers")
        off = off if isinstance(off, list) else []
        if name not in off:
            keys = ["projects", project, "disabledMcpServers"]
            created = _new_keys(data, keys)  # so mcp-on takes the list out again
            entry["disabledMcpServers"] = [*off, name]
            edits.append({"path": keys, "op": "add", "item": name, "created": created})
    if not edits:
        return "already off"
    _write_json(path, data)
    return [{"file": path, "op": "projects", "edits": edits}]


def _claude_on(rec: dict) -> str:
    """Reverse the edits of ``_claude_off`` in one write, leaving any the user changed since."""
    data = _read_json(rec["file"])
    if data is None:
        return "has comments or is not plain JSON"
    changed = False
    for e in reversed(rec["edits"]):
        keys, item = e["path"], e["item"]
        parent = _dig(data, keys[:-1], create=False)
        if parent is None:
            continue  # the project is gone
        items = parent.get(keys[-1], [])
        if not isinstance(items, list) or (item in items) != (e["op"] == "add"):
            continue
        if e["op"] == "add":
            parent[keys[-1]] = [x for x in items if x != item]
            _prune(data, keys, e["created"])
        else:
            parent[keys[-1]] = [*items, item]
        changed = True
    if not changed:
        return "already on"
    _write_json(rec["file"], data)
    return ""


# ---- is it already off? ------------------------------------------------------------------- #


def already_off(name: str, file: str = "", aliases: tuple[str, ...] = ()) -> bool:
    """True when the agent's own switch (not the server's config entry, which
    ``overhead.configured`` reads) has the server off already."""
    how = surface.current().mcp_switch
    if how == "gemini":
        data = _read_json(os.path.join(gemini_dir(), "mcp-server-enablement.json")) or {}
        state = data.get(name.lower().strip())
        return isinstance(state, dict) and state.get("enabled") is False
    if how == "copilot":
        data = _read_json(_home(".copilot", "settings.json")) or {}
        return name in (data.get("disabledMcpServers") or [])
    if how == "qwen" and file:
        data = _read_json(file) or {}
        return name in ((data.get("mcp") or {}).get("excluded") or [])
    if how == "claude":
        return _claude_already_off(_claude_names(name, aliases))
    return False


def _claude_already_off(names: list[str]) -> bool:
    """True when every project has every name off: in ``disabledMcpServers``, or taken out of
    ``enabledMcpServers`` by TokenOps and not put back. A server merely absent from
    ``enabledMcpServers`` is not known to be off: the desktop app loads some regardless."""
    projects = (_read_json(claude_json()) or {}).get("projects")
    entries = [(p, e) for p, e in projects.items() if isinstance(e, dict)] if projects else []
    taken = {
        (e["path"][1], e["item"])
        for rec in _state()
        if rec.get("op") == "projects"
        for e in rec["edits"]
        if e["op"] == "remove"
    }
    return bool(entries) and all(
        n in (e.get("disabledMcpServers") or [])
        or ((p, n) in taken and n not in (e.get("enabledMcpServers") or []))
        for p, e in entries
        for n in names
    )


# ---- planning and applying ---------------------------------------------------------------- #


def plan(name: str, file: str, aliases: tuple[str, ...] = ()) -> Target:
    """What turning ``name`` off would change, without changing it."""
    s = surface.current()
    how = s.mcp_switch
    manual = s.mcp_off.format(name=name) if s.mcp_off else ""
    if how == "gemini":
        p = os.path.join(gemini_dir(), "mcp-server-enablement.json")
        return Target(name, p, f'"{name.lower().strip()}": {{"enabled": false}}')
    if how == "qwen":
        p = file or _home(".qwen", "settings.json")
        return Target(name, p, f'add "{name}" to mcp.excluded')
    if how == "copilot":
        p = _home(".copilot", "settings.json")
        return Target(name, p, f'add "{name}" to disabledMcpServers')
    if how == "codex":
        return Target(name, file, f"enabled = false under [mcp_servers.{name}]")
    if how == "antigravity":
        return Target(name, file, f'"disabled": true for "{name}"')
    if how == "opencode":
        if file.endswith(".jsonc"):
            return Target(
                name, manual=manual + " (opencode.jsonc keeps comments TokenOps would lose)"
            )
        return Target(name, file, f'"enabled": false for "{name}"')
    if how == "claude":
        if name.startswith("plugin_"):
            return Target(name, manual=manual + " (plugin servers are named by their plugin)")
        writes = _claude_names(name, aliases)
        quoted = ", ".join(f'"{w}"' for w in writes)
        change = f"{quoted} off in every project (disabledMcpServers)"
        return Target(name, claude_json(), change, aliases=aliases, writes=writes)
    return Target(name, manual=manual or f"{s.name} has no MCP servers to turn off")


def _off(t: Target) -> list[dict] | str:
    s = surface.current()
    how = s.mcp_switch
    if how == "gemini":
        r = _set_value(t.file, [t.name.lower().strip()], {"enabled": False})
    elif how == "qwen":
        r = _list_add(t.file, ["mcp", "excluded"], t.name)
    elif how == "copilot":
        r = _list_add(t.file, ["disabledMcpServers"], t.name)
    elif how == "codex":
        r = _codex_off(t.file, t.name)
    elif how == "antigravity":
        r = _set_value(t.file, ["mcpServers", t.name, "disabled"], True)
    elif how == "opencode":
        data = _read_json(t.file) or {}
        mcp = data.get("mcp") or {}
        nested = isinstance(mcp.get("servers"), dict) and t.name in mcp["servers"]
        keys = ["mcp", "servers", t.name] if nested else ["mcp", t.name]
        r = _set_value(t.file, [*keys, "enabled"], False)
    elif how == "claude":
        return _claude_off(t.writes)
    else:
        return "cannot be changed by TokenOps"
    return [r] if isinstance(r, dict) else r


def claude_running(listing: Callable[[], list[str]] | None = None) -> bool:
    """True when a Claude Code process runs (the CLI, or its npm package under node). The
    Claude desktop app (``Claude.exe``) is not Claude Code; sessions it starts are."""
    lines = (listing or _processes)()
    for line in lines:
        exe = re.split(r"[\\/]", line.split("|", 1)[0].strip().strip('"'))[-1]
        if exe in ("claude", "claude.exe") or "@anthropic-ai/claude-code" in line.replace(
            "\\", "/"
        ):
            return True
    return False


def _processes() -> list[str]:
    """``name|command line`` per process. When they cannot be listed, one line that reads as
    Claude Code running: better to refuse than to risk the file."""
    unknown = ["claude|unknown"]
    if sys.platform == "win32":
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | ForEach-Object { $_.Name + '|' + $_.CommandLine }",
        ]
    else:
        cmd = ["ps", "-A", "-o", "comm=,args="]
    try:
        done = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return unknown
    lines = [x for x in (done.stdout or "").splitlines() if x.strip()]
    if done.returncode != 0 or not lines:
        return unknown
    if sys.platform == "win32":
        return lines
    return [x.split(None, 1)[0] + "|" + x for x in lines]


def _self_command() -> str:
    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else "tokenops_cli.py"
    return f'"{sys.executable}" "{script}"'


# ---- the commands ------------------------------------------------------------------------- #


def candidates(
    diagnose: Callable[[int, int], object], days: int
) -> list[tuple[str, str, tuple[str, ...]]]:
    """(server, the file that sets it up, its other names) for every server the doctor finds
    unused, less those already off (old sessions still show them loaded)."""
    d = diagnose(days, 0)
    out: list[tuple[str, str, tuple[str, ...]]] = []
    for u in getattr(d, "unused", []):
        if u.kind == "server" and not already_off(u.name, "", u.aliases):
            out.append((u.name, "", u.aliases))
    files = getattr(d, "unused_files", {}) or {}
    for name in getattr(d, "unused_config", []):
        out.append((name, files.get(name, ""), ()))
    return out


def _parse(words: list[str]) -> tuple[int, bool, list[str]]:
    days, apply, names = DAYS, False, []
    for w in words:
        if w.isdigit() and not apply:
            days = int(w)
        elif w.lower().rstrip("d").isdigit() and not apply:
            days = int(w.lower().rstrip("d"))
        elif w == "apply" and not apply:
            apply = True
        else:
            names.append(w.strip(","))
    return max(days, 1), apply, [n for n in names if n]


def off_command(words: list[str], diagnose: Callable[[int, int], object]) -> str:
    s = surface.current()
    cmd = s.saver.rsplit(" ", 1)[0]
    days, apply, picked = _parse(words)
    if not s.mcp_switch and not s.mcp_off:
        return f"{s.name} has no MCP servers, so there is nothing to turn off."
    found = candidates(diagnose, days)
    if not found:
        return (
            f"No MCP server is set up in {s.name} and left uncalled in the last {days} days. "
            "Nothing to turn off."
        )
    targets = [plan(*c) for c in found]
    if not apply:
        return _dry_run(targets, days, cmd)
    by_name = {n.lower(): t for t in targets for n in (t.name, t.pick)}
    if picked in (["all"], ["ALL"]):
        chosen = [t for t in targets if not t.manual]
    else:
        chosen, unknown = [], []
        for n in picked:
            t = by_name.get(n.lower())
            (chosen.append(t) if t else unknown.append(n))
        if unknown:
            return (
                f"Not in the list of servers left uncalled in {days} days: {', '.join(unknown)}. "
                f"Run {cmd} mcp-off {days} to see the list. TokenOps only turns off servers you "
                f"did not call; turn others off in {s.name} itself."
            )
    if not chosen:
        return f"Pick the servers to turn off: {cmd} mcp-off {days} apply <name> ... (or all)."
    if s.mcp_switch == "claude" and claude_running():
        names = " ".join(_quote(t.pick) for t in chosen)
        return (
            "Claude Code rewrites ~/.claude.json while it runs, so TokenOps changes it only while "
            "Claude Code is closed. Quit every Claude Code session (the terminal and the IDE "
            "ones), then run this in a terminal:\n"
            f"  {_self_command()} saver mcp-off {days} apply {names}"
        )
    return _apply(chosen, cmd)


def _quote(name: str) -> str:
    return f'"{name}"' if re.search(r"\s", name) else name


def _dry_run(targets: list[Target], days: int, cmd: str) -> str:
    s = surface.current()
    lines = [
        f"MCP servers set up in {s.name} and not called in the last {days} days "
        "(dry run, nothing changed):"
    ]
    can = [t for t in targets if not t.manual]
    for t in targets:
        if t.manual:
            lines.append(f"  - {t.label}: by hand, {t.manual}")
        else:
            lines.append(f"  - {t.label}: {t.change} in {t.file}")
    if can:
        example = " ".join(_quote(t.pick) for t in can[:2])
        lines += [
            "",
            f"Turn the ones you pick off: {cmd} mcp-off {days} apply {example} (or all).",
            f"TokenOps keeps a copy of each file and a record; {cmd} mcp-on turns them back on.",
            "It takes effect from your next session.",
        ]
        if s.mcp_switch == "claude":
            lines.append(
                "Claude Code must be closed while TokenOps changes ~/.claude.json; run it from "
                "Claude Code and TokenOps prints the command to run once it is closed."
            )
            lines.append(PER_PROJECT)
    return "\n".join(lines)


def _apply(chosen: list[Target], cmd: str) -> str:
    state = _state()
    lines: list[str] = []
    backed: set[str] = set()
    done = 0
    for t in chosen:
        if t.manual:
            lines.append(f"  - {t.label}: by hand, {t.manual}")
            continue
        if t.file not in backed:
            backup = _backup(t.file)
            backed.add(t.file)
        else:
            backup = ""
        try:
            r = _off(t)
        except OSError as e:
            r = f"could not be written ({e.strerror or e})"
        if isinstance(r, str):
            why = "was already off" if r == "already off" else f"not changed: {t.file} {r}"
            lines.append(f"  - {t.label}: {why}")
            continue
        at = time.strftime("%Y-%m-%dT%H:%M:%S")
        about = {"server": t.pick, "label": t.label, "at": at, "backup": backup}
        state += [{**rec, **about} for rec in r]
        done += 1
        lines.append(f"  - {t.label}: off ({t.change} in {t.file})")
    _save_state(state)
    head = (
        f"Turned off {done} MCP server{'s' if done != 1 else ''}:"
        if done
        else "Nothing turned off:"
    )
    tail = [
        "",
        "They stay off from your next session. "
        f"Turn one back on with {cmd} mcp-on <name>, or all with {cmd} mcp-on all.",
    ]
    if surface.current().mcp_switch == "claude":
        tail.append(PER_PROJECT)
    return "\n".join([head, *lines, *(tail if done else [])])


def on_command(words: list[str]) -> str:
    s = surface.current()
    cmd = s.saver.rsplit(" ", 1)[0]
    state = _state()
    if not state:
        return f"TokenOps has not turned off any MCP server in {s.name}."
    names = sorted({r["server"] for r in state})
    if not words:
        listed = "; ".join(sorted({r.get("label") or r["server"] for r in state}))
        return (
            f"MCP servers TokenOps turned off in {s.name}: {listed}.\n"
            f"Turn one back on with {cmd} mcp-on <name>, or all with {cmd} mcp-on all."
        )
    want = {w.lower() for w in words}
    if "all" not in want:
        unknown = [w for w in words if w.lower() not in {n.lower() for n in names}]
        if unknown:
            return f"TokenOps did not turn off {', '.join(unknown)}. It turned off: {', '.join(names)}."
    if s.mcp_switch == "claude" and claude_running():
        return (
            "Claude Code rewrites ~/.claude.json while it runs. Quit every Claude Code session, "
            f"then run this in a terminal:\n  {_self_command()} saver mcp-on {' '.join(words)}"
        )
    keep, lines, back = [], [], set()
    for rec in reversed(state):
        if "all" not in want and rec["server"].lower() not in want:
            keep.append(rec)
            continue
        try:
            why = _undo(rec)
        except OSError as e:
            why = f"could not be written ({e.strerror or e})"
        if why and why != "already on":
            keep.append(rec)
            name = rec.get("label") or rec["server"]
            lines.append(f"  - {name}: not changed, {rec['file']} {why}")
        else:
            back.add(rec.get("label") or rec["server"])
    _save_state(list(reversed(keep)))
    head = (
        f"Turned back on: {'; '.join(sorted(back))}. They load from your next session."
        if back
        else "Nothing turned back on."
    )
    return "\n".join([head, *lines])


def command(words: list[str], diagnose: Callable[[int, int], object]) -> str:
    """``saver mcp-off ...`` or ``saver mcp-on ...``."""
    if words[0] == "mcp-on":
        return on_command(words[1:])
    return off_command(words[1:], diagnose)
