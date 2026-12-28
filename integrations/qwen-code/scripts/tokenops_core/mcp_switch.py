"""How each agent's MCP servers are switched off and back on (the ``mcp`` saver, ``mcp_auto``).

TokenOps only uses controls the agent documents: a setting in a settings file, or its own
``mcp disable`` command. It never writes a file the agent keeps for itself (Claude Code's
``~/.claude.json``, Gemini CLI's ``mcp-server-enablement.json``). Per agent (``Surface.mcp_switch``):

* ``claude``: ``deniedMcpServers`` in the user's ``settings.json``. Every project: the docs name
  no project scope for it.
* ``codex``: ``enabled = false`` in the ``config.toml`` that sets the server up. Not an override in
  the project's file: Codex refuses to start ("invalid transport") when an override outlives the
  server it switches off.
* ``gemini``, ``qwen``: ``mcp.excluded`` in the project's ``settings.json``.
* ``opencode``: ``"enabled": false`` in the project's ``opencode.json``, or ``"disabled": true`` on the
  server itself in the newer ``mcp.servers`` layout.
* ``copilot``, ``antigravity``: ``copilot mcp disable``, ``agy mcp disable``. Every project.

A project's file is used only when git does not track it: a tracked one is shared with your team,
so TokenOps then changes the user's file, or says how to do it by hand. Each file is copied before
its first change, and a record holds what to undo, so later edits of yours stay. A JSON file with
comments is never rewritten, since they would be lost.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field

from . import overhead, settings, surface
from .mcp_store import git_root, same_path

PROJECT, EVERYWHERE = "project", "global"
_MISSING = {"__missing__": True}  # a value that was not there before TokenOps set it
_COMMENTS = "has comments or is not plain JSON"
_ODD = "is not laid out as expected"
ON_ALREADY = "already on"


@dataclass
class Target:
    """One server and how it would be switched off."""

    name: str  # as the doctor names it, and as the user types it
    file: str = ""  # the file that changes ('' when TokenOps cannot)
    change: str = ""  # what changes in it, for the dry run
    manual: str = ""  # when TokenOps cannot: the step to do by hand
    aliases: tuple[str, ...] = ()  # its other names in the logs (``overhead.Unused.aliases``)
    scope: str = EVERYWHERE  # ``PROJECT`` when only this project changes
    edit: dict = field(default_factory=dict)  # the edit ``off`` makes, as its record starts out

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


def claude_settings() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return os.path.join(base, "settings.json") if base else _home(".claude", "settings.json")


def _user_settings(how: str) -> str:
    """The user's settings file of an agent that has one ``settings.json`` for every project."""
    if how == "gemini":
        base = os.environ.get("GEMINI_CLI_HOME") or os.path.expanduser("~")
        return os.path.join(base, ".gemini", "settings.json")
    if how == "copilot":
        return os.path.join(os.environ.get("COPILOT_HOME") or _home(".copilot"), "settings.json")
    return _home(".qwen", "settings.json")


def _tracked(path: str) -> bool:
    """Whether git tracks ``path``: then it is shared with everyone who works on the project."""
    if not os.path.exists(path):
        return False
    try:
        done = subprocess.run(
            ["git", "-C", os.path.dirname(path), "ls-files", "--error-unmatch", path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return bool(git_root(os.path.dirname(path)))  # cannot tell: do not touch it
    return done.returncode == 0


def _trusted(cwd: str) -> bool:
    """Whether Gemini CLI reads this folder's settings: with folder trust on, which is the default
    (0.74.0), only when the folder is trusted."""
    user = _user_settings("gemini")
    trust = ((read_json(user) or {}).get("security") or {}).get("folderTrust") or {}
    if trust.get("enabled") is False:
        return True
    known = read_json(os.path.join(os.path.dirname(user), "trustedFolders.json")) or {}
    at = os.path.abspath(cwd)
    while True:
        for folder, level in known.items():
            if same_path(folder, at):
                return level != "DO_NOT_TRUST"
            if level == "TRUST_PARENT" and same_path(os.path.dirname(folder), at):
                return True
        if os.path.dirname(at) == at:
            return False
        at = os.path.dirname(at)


def _project_file(cwd: str, *parts: str) -> str:
    """The project's own settings file, or '' where it must not be used: no project, or git
    tracks the file."""
    if not cwd or same_path(cwd, os.path.expanduser("~")):
        return ""
    path = os.path.join(cwd, *parts)
    return "" if _tracked(path) else path


def scope_of(file: str, cwd: str) -> str:
    """Whether a config file belongs to this project or to every one."""
    return PROJECT if _inside(file, cwd) else EVERYWHERE


def claude_servers(cwd: str) -> dict[str, str]:
    """``overhead.key``: name, of the servers in Claude Code's config. Read only."""
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    data = read_json(os.path.join(base, ".claude.json") if base else _home(".claude.json")) or {}
    local = [p for p in (data.get("projects") or {}).values() if isinstance(p, dict)]
    shared = read_json(os.path.join(cwd, ".mcp.json")) or {}
    out: dict[str, str] = {}
    for entry in (data, shared, *local):
        for name in entry.get("mcpServers") or {}:
            out.setdefault(overhead.key(name), name)
    return out


def _inside(path: str, folder: str) -> bool:
    if not folder:
        return False
    a, b = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return a.startswith(b.rstrip(os.sep) + os.sep)


def read_json(path: str) -> dict | None:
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
    path = os.path.realpath(path)  # keep a link to a dotfiles folder a link
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tokenops-tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    if os.path.exists(path):
        shutil.copymode(path, tmp)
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


# ---- the edits ----------------------------------------------------------------------------- #
#
# An edit is a record: ``op``, the ``file``, and what to undo. ``_do`` makes it and fills in what
# was there; ``undo`` reverses it; ``state`` says whether it still holds.


def _dig(data: dict, path: list[str], create: bool) -> dict | None:
    for part in path:
        nxt = data.get(part)
        if not isinstance(nxt, dict):
            if not create or nxt is not None:
                return None
            nxt = data[part] = {}
        data = nxt
    return data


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


def _add(rec: dict) -> str:
    """Add ``items`` to the list at ``path`` in a JSON file."""
    data = read_json(rec["file"])
    if data is None:
        return _COMMENTS
    keys = rec["path"]
    created = _new_keys(data, keys)
    parent = _dig(data, keys[:-1], create=True)
    old = parent.get(keys[-1], []) if parent is not None else None
    if parent is None or not isinstance(old, list):
        return _ODD
    items = [i for i in rec["items"] if i not in old]
    if not items:
        return "already off"
    parent[keys[-1]] = [*old, *items]
    _write_json(rec["file"], data)
    rec.update(items=items, created=created)
    return ""


def _remove(rec: dict) -> str:
    data = read_json(rec["file"])
    if data is None:
        return _COMMENTS
    keys = rec["path"]
    parent = _dig(data, keys[:-1], create=False)
    old = parent.get(keys[-1]) if parent else None
    if not isinstance(old, list) or not any(i in old for i in rec["items"]):
        return ON_ALREADY
    parent[keys[-1]] = [i for i in old if i not in rec["items"]]  # type: ignore[index]
    # an empty deny list is the same as none, and Claude Code's own settings leave none behind
    _prune(data, keys, max(rec.get("created", 0), 1 if keys == ["deniedMcpServers"] else 0))
    _write_or_delete(rec, data)
    return ""


def _set(rec: dict) -> str:
    """Set ``path`` (the last key is the field) to ``value`` in a JSON file."""
    data = read_json(rec["file"])
    if data is None:
        return _COMMENTS
    keys = rec["path"]
    created = _new_keys(data, keys)
    parent = _dig(data, keys[:-1], create=True)
    if parent is None:
        return _ODD
    prev = parent.get(keys[-1], _MISSING)
    if prev == rec["value"]:
        return "already off"
    parent[keys[-1]] = rec["value"]
    _write_json(rec["file"], data)
    rec.update(prev=prev, created=created)
    return ""


def _unset(rec: dict) -> str:
    data = read_json(rec["file"])
    if data is None:
        return _COMMENTS
    keys = rec["path"]
    parent = _dig(data, keys[:-1], create=False)
    if parent is None or parent.get(keys[-1]) != rec["value"]:
        return ON_ALREADY  # gone, or yours now
    if rec["prev"] == _MISSING:
        del parent[keys[-1]]
        _prune(data, keys[:-1], max(rec.get("created", 1) - 1, 0))
    else:
        parent[keys[-1]] = rec["prev"]
    _write_or_delete(rec, data)
    return ""


def _write_or_delete(rec: dict, data: dict) -> None:
    """Write the file, or remove it (and its folder) when TokenOps made it and it is empty."""
    path = rec["file"]
    if data or not rec.get("new_file"):
        _write_json(path, data)
        return
    os.remove(path)
    try:
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass  # holds other files


_TOML_TABLE = re.compile(r"^\s*\[mcp_servers\.(\"[^\"]+\"|[A-Za-z0-9_-]+)\]\s*(#.*)?$")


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


def _toml_lines(path: str) -> list[str] | None:
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read().splitlines(keepends=True)
    except OSError:
        return None


def _toml_line(lines: list[str], span: tuple[int, int], key: str) -> int | None:
    """The line that sets ``key`` in a table."""
    for i in range(span[0] + 1, span[1]):
        if re.match(rf"^\s*{key}\s*=", lines[i]):
            return i
    return None


def _toml_set(rec: dict) -> str:
    """``key = value`` in the server's ``[mcp_servers.<name>]`` table (Codex)."""
    lines = _toml_lines(rec["file"])
    if lines is None:
        return "cannot be read"
    span = _toml_table(lines, rec["server"])
    if span is None:
        return f"has no [mcp_servers.{rec['server']}] table"
    nl = "\r\n" if lines[span[0]].endswith("\r\n") else "\n"
    if not lines[span[0]].endswith("\n"):
        lines[span[0]] += nl
    new = f"{rec['key']} = {rec['value']}{nl}"
    at = _toml_line(lines, span, rec["key"])
    if at is None:
        prev = None
        lines.insert(span[0] + 1, new)
    else:
        prev = lines[at]
        if prev.split("#")[0].split("=", 1)[1].strip() == rec["value"]:
            return "already off"
        if prev.count("[") != prev.count("]"):
            return _ODD  # a list over several lines
        lines[at] = new
    _write_text(rec["file"], "".join(lines))
    rec["prev"] = prev
    return ""


def _toml_unset(rec: dict) -> str:
    lines = _toml_lines(rec["file"])
    if lines is None:
        return "cannot be read"
    span = _toml_table(lines, rec["server"])
    at = _toml_line(lines, span, rec["key"]) if span else None
    if at is None or lines[at].split("=", 1)[1].strip() != rec["value"]:
        return ON_ALREADY
    if rec.get("prev"):
        lines[at] = rec["prev"]
    else:
        del lines[at]
    _write_text(rec["file"], "".join(lines))
    return ""


#: Agents switched by their own command, and what it is called.
CLI = {"copilot": "copilot", "antigravity": "agy"}
#: Names safe to hand to a command: on Windows these commands are ``.cmd`` files, whose shell would
#: read other characters.
_PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def _cli(rec: dict, verb: str) -> str:
    """Run ``<agent> mcp disable|enable <name>``; '' when it worked."""
    program = shutil.which(rec["program"])
    if program is None:
        return f"needs the {rec['program']} command, which is not on the PATH"
    try:
        done = subprocess.run(
            [program, "mcp", verb, rec["server"]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as e:
        return f"was not changed: {rec['program']} mcp {verb} failed ({type(e).__name__})"
    if done.returncode:
        said = " ".join(done.stdout.decode("utf-8", "replace").split())[:120]
        return f"was not changed: {rec['program']} mcp {verb} failed ({said})"
    return ""


def _do(rec: dict) -> str:
    """Make the edit: '' when done, else why not."""
    op = rec["op"]
    if op == "cli":
        why = _cli(rec, "disable")
        if not why and state(rec) != "off":
            why = f"was not changed by {rec['program']} mcp disable"
        return why
    rec["new_file"] = not os.path.exists(rec["file"])
    return {"add": _add, "set": _set, "toml": _toml_set}[op](rec)


def undo(rec: dict) -> str:
    """Reverse one record: '' when done, ``ON_ALREADY`` when there is nothing left to undo, else
    why it could not be."""
    op = rec["op"]
    if op == "cli":
        return _cli(rec, "enable") if state(rec) == "off" else ON_ALREADY
    if not os.path.exists(rec["file"]):
        return ON_ALREADY
    return {"add": _remove, "set": _unset, "toml": _toml_unset}[op](rec)


def state(rec: dict) -> str:
    """Whether a record still holds: ``off``; ``on`` when someone switched the server back on;
    ``gone`` when the server or its file is; ``unknown`` when the file cannot be read."""
    path, op = rec["file"], rec["op"]
    if op == "toml":
        lines = _toml_lines(path)
        if lines is None:
            return "unknown" if os.path.exists(path) else "gone"
        span = _toml_table(lines, rec["server"])
        if span is None:
            return "gone"
        at = _toml_line(lines, span, rec["key"])
        same = at is not None and lines[at].split("#")[0].split("=", 1)[1].strip() == rec["value"]
        return "off" if same else "on"
    data = read_json(path)
    if data is None:
        return "unknown"
    if op == "cli":
        if rec["program"] == "copilot":
            return "off" if rec["server"] in (data.get("disabledMcpServers") or []) else "on"
        spec = (data.get("mcpServers") or {}).get(rec["server"])
        if not isinstance(spec, dict):
            return "gone"
        return "off" if spec.get("disabled") else "on"
    if op == "add":
        parent = _dig(data, rec["path"][:-1], create=False) or {}
        items = parent.get(rec["path"][-1])
        # a deny list holds every name of one server; an exclude list may carry the user's own too
        ours = rec["items"] if rec["path"] == ["deniedMcpServers"] else rec["items"][:1]
        kept = isinstance(items, list) and all(i in items for i in ours)
        return "off" if kept else "on"
    parent = _dig(data, rec["path"][:-1], create=False)
    if parent is None:
        return "gone"
    return "off" if parent.get(rec["path"][-1]) == rec["value"] else "on"


# ---- is it off already? -------------------------------------------------------------------- #


def _claude_name(name: str) -> str:
    """The name ``/mcp`` saves: tool prefixes spell claude.ai connectors ``claude_ai_Gmail``."""
    if name.startswith("claude_ai_"):
        return "claude.ai " + name[len("claude_ai_") :].replace("_", " ")
    return name


def _claude_names(name: str, aliases: tuple[str, ...]) -> list[str]:
    """Every name Claude Code may know the server by. A connector is ``claude.ai Gmail`` in the
    terminal and an id in the desktop app, while the doctor shows both as ``Gmail``; a deny
    entry matches the exact name, and one that matches nothing does no harm."""
    names = [name, *aliases]
    return list(dict.fromkeys([*names, *map(_claude_name, names)]))


def _denied(data: dict) -> list | None:
    """The deny list in Claude Code's settings; None when it is not a list."""
    entries = data.get("deniedMcpServers", [])
    return entries if isinstance(entries, list) else None


def already_off(
    name: str, file: str = "", aliases: tuple[str, ...] = (), cwd: str | None = None
) -> bool:
    """True when the agent's own switch (not the server's own entry, which
    ``overhead.configured`` reads) has the server off already."""
    how = surface.current().mcp_switch
    if how == "copilot":
        data = read_json(_user_settings(how)) or {}
        return name in (data.get("disabledMcpServers") or [])
    if how in ("gemini", "qwen"):
        files = [_user_settings(how), file]
        files += [os.path.join(cwd, f".{how}", "settings.json")] if cwd else []
        return any(
            name in (((read_json(f) or {}).get("mcp") or {}).get("excluded") or [])
            for f in files
            if f
        )
    if how == "opencode" and cwd:
        for each in ("opencode.json", "opencode.jsonc"):
            spec = ((read_json(os.path.join(cwd, each)) or {}).get("mcp") or {}).get(name)
            if isinstance(spec, dict) and spec.get("enabled") is False:
                return True
    if how == "codex" and cwd:
        path = os.path.join(cwd, ".codex", "config.toml")
        lines = _toml_lines(path) or []
        span = _toml_table(lines, name)
        at = _toml_line(lines, span, "enabled") if span else None
        return at is not None and lines[at].split("#")[0].split("=", 1)[1].strip() == "false"
    if how == "claude":
        entries = _denied(read_json(claude_settings()) or {}) or []
        names = _claude_names(name, aliases)
        # ``claude_ai_X`` is how tool names spell ``claude.ai X``, not a server's own name
        real = [n for n in names if _claude_name(n) == n]
        return all({"serverName": n} in entries for n in real)
    return False


# ---- planning and switching ---------------------------------------------------------------- #


def plan(name: str, file: str, aliases: tuple[str, ...] = (), cwd: str = "") -> Target:
    """How ``name`` would be switched off, without changing anything. ``file`` sets the server
    up; ``cwd`` is the project the agent runs in ('' for none)."""
    s = surface.current()
    how = s.mcp_switch
    by_hand = s.mcp_off.format(name=name) if s.mcp_off else f"{s.name} has no switch for it"

    def manual(why: str = "") -> Target:
        return Target(name, manual=by_hand + (f" ({why})" if why else ""), aliases=aliases)

    def target(path: str, change: str, edit: dict, scope: str = EVERYWHERE) -> Target:
        if path.endswith((".json", ".jsonc")) and edit["op"] != "cli" and read_json(path) is None:
            return manual(f"TokenOps would lose the comments in {path}")
        return Target(name, path, change, "", aliases, scope, {**edit, "file": path})

    if how == "claude":
        if name.startswith("plugin"):
            return manual("plugin servers are named by their plugin")
        writes = _claude_names(name, aliases)
        return target(
            claude_settings(),
            f"add {', '.join(json.dumps(w) for w in writes)} to deniedMcpServers",
            {
                "op": "add",
                "path": ["deniedMcpServers"],
                "items": [{"serverName": w} for w in writes],
            },
        )
    if how in ("gemini", "qwen"):
        path = _project_file(cwd, f".{how}", "settings.json")
        if path and how == "gemini" and not _trusted(cwd):
            path = ""
        scope = PROJECT if path else EVERYWHERE
        items = [name]
        if path and how == "qwen" and "excluded" not in ((read_json(path) or {}).get("mcp") or {}):
            # its docs do not say that the project's list adds to the user's, so carry it over
            user = ((read_json(_user_settings(how)) or {}).get("mcp") or {}).get("excluded")
            items += [i for i in user or [] if i != name]
        edit = {"op": "add", "path": ["mcp", "excluded"], "items": items}
        return target(
            path or _user_settings(how), f"add {json.dumps(name)} to mcp.excluded", edit, scope
        )
    if how == "opencode":
        return _plan_opencode(name, file, cwd, target, manual)
    if how == "codex":
        scope = PROJECT if _inside(file, cwd) else EVERYWHERE
        if scope == PROJECT and _tracked(file):
            return manual("this project's config.toml is in git, so your team shares it")
        edit = {"op": "toml", "server": name, "key": "enabled", "value": "false"}
        return target(file, f"enabled = false under [mcp_servers.{name}]", edit, scope)
    if how in CLI:
        if not _PLAIN.fullmatch(name):
            return manual()
        program = CLI[how]
        path = _user_settings(how) if how == "copilot" else file
        edit = {"op": "cli", "program": program, "server": name}
        return target(path, f"run {program} mcp disable {name}", edit)
    return manual()


def _plan_opencode(name: str, file: str, cwd: str, target, manual) -> Target:  # type: ignore[no-untyped-def]
    mcp = (read_json(file) or {}).get("mcp") or {}
    inside = _inside(file, cwd)
    shared = "this project's opencode.json is in git, so your team shares it"
    if isinstance(mcp.get("servers"), dict) and name in mcp["servers"]:  # version 2's layout
        if inside and _tracked(file):
            return manual(shared)
        edit = {"op": "set", "path": ["mcp", "servers", name, "disabled"], "value": True}
        return target(
            file, f'"disabled": true for "{name}"', edit, PROJECT if inside else EVERYWHERE
        )
    edit = {"op": "set", "path": ["mcp", name, "enabled"], "value": False}
    change = f'"enabled": false for "{name}"'
    path = _project_file(cwd, "opencode.json")
    if path and not os.path.exists(os.path.join(cwd, "opencode.jsonc")):
        return target(path, change, edit, PROJECT)
    return manual(shared) if inside else target(file, change, edit)


def plan_tools(name: str, file: str, keep: list[str], cwd: str = "") -> Target | None:
    """How ``name`` would be cut to the tools in ``keep`` with the agent's documented allowlist
    (Gemini CLI's ``includeTools``, Codex's ``enabled_tools``), in the file that sets the server up:
    Gemini CLI replaces a server's whole entry when another file names it. None where the agent
    documents no such list, you set one yourself, or the file is shared."""
    how = surface.current().mcp_switch
    inside = _inside(file, cwd)
    if how not in ("gemini", "codex") or not keep or (inside and _tracked(file)):
        return None
    scope = PROJECT if inside else EVERYWHERE
    if how == "gemini":
        spec = ((read_json(file) or {}).get("mcpServers") or {}).get(name)
        if not isinstance(spec, dict) or "includeTools" in spec or "excludeTools" in spec:
            return None
        path = ["mcpServers", name, "includeTools"]
        change = f"includeTools {json.dumps(keep)} for {json.dumps(name)}"
        edit = {"op": "set", "path": path, "value": keep}
    else:
        lines = _toml_lines(file) or []
        span = _toml_table(lines, name)
        if span is None or any(
            _toml_line(lines, span, k) is not None for k in ("enabled_tools", "disabled_tools")
        ):
            return None
        change = f"enabled_tools = {json.dumps(keep)} under [mcp_servers.{name}]"
        edit = {"op": "toml", "server": name, "key": "enabled_tools", "value": json.dumps(keep)}
    return Target(name, file, change, "", (), scope, {**edit, "file": file})


def off(t: Target, backup: bool = True) -> dict | str:
    """Switch it off: the record that undoes it, or why not. ``backup=False``: the file was copied
    already, for an edit just before this one."""
    if t.manual:
        return t.manual
    rec = dict(t.edit)
    try:
        copy = _backup(t.file) if backup else ""
        why = _do(rec)
    except OSError as e:
        return f"{t.file} could not be written ({e.strerror or e})"
    if why:
        return why if rec["op"] == "cli" else f"{t.file} {why}"
    return {**rec, "backup": copy}
