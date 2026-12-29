"""TokenOps' entries in the user's own hooks file, ``~/.cursor/hooks.json``.

Cursor's new app (the Agents window, "Grok Build") loads a plugin's skills but not its hooks: it
runs only the hooks in the ``hooks.json`` files and in Claude Code's settings files (checked in
3.35.11 and 3.36.19). The classic editor runs both. So TokenOps adds its hooks to the user's file,
with ``user`` as their last word, and the plugin's own hooks step aside for an event the file
covers (``covers``): nothing runs or counts twice. Everything else in the file is kept.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import time

from tokenops_core import settings

from . import ledger

PLUGIN = pathlib.Path(__file__).resolve().parents[2]
#: The last word of every command TokenOps writes, and how its entries are found again.
SOURCE = "user"
_OURS = re.compile(
    r"""^(?:& )?(?P<q>["']?)(?P<bin>.*[\\/]bin[\\/]tokenops(?:\.cmd)?)(?P=q) hook \w+ user$"""
)
#: A chat this young may still be running its first hooks.
GRACE = 60


def path() -> pathlib.Path:
    home = os.environ.get("TOKENOPS_CURSOR_HOME") or os.path.join(
        os.path.expanduser("~"), ".cursor"
    )
    return pathlib.Path(home) / "hooks.json"


def command(event: str) -> str:
    """The full path, since Cursor picks the folder a user hook runs in."""
    if os.name != "nt":
        return f"{shlex.quote(str(PLUGIN / 'bin' / 'tokenops'))} hook {event} {SOURCE}"
    exe = (PLUGIN / "bin" / "tokenops.cmd").as_posix()
    if re.search(r"[^\w:/.~-]", exe):  # PowerShell: quoted, with '' for a quote in the path
        exe = "& '" + exe.replace("'", "''") + "'"
    return f"{exe} hook {event} {SOURCE}"


def _wanted() -> dict[str, list[dict]]:
    """The plugin's own hooks, as entries for the user's file."""
    raw = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    return {
        event: [{**entry, "command": command(event)} for entry in entries]
        for event, entries in raw["hooks"].items()
    }


def _load() -> dict:
    """The user's file; {} when there is none. ValueError when it is not one we can safely edit."""
    try:
        text = path().read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("it is not a JSON object")
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise ValueError('its "hooks" are not lists by event')
    return data


def _launcher(entry: object) -> str:
    """The launcher an entry of ours runs, or ''."""
    text = entry.get("command") if isinstance(entry, dict) else None
    found = _OURS.match(text) if isinstance(text, str) else None
    if not found:
        return ""
    return found["bin"].replace("''", "'") if found["q"] == "'" else found["bin"]


def covers(event: str) -> bool:
    """Whether the user's file runs TokenOps for this event, with a launcher that exists."""
    try:
        entries = _load().get("hooks", {}).get(event, [])
    except (OSError, ValueError):
        return False
    return any(os.path.isfile(exe) for exe in map(_launcher, entries) if exe)


def _without_ours(data: dict) -> dict[str, list]:
    kept = {e: [x for x in v if not _launcher(x)] for e, v in data.get("hooks", {}).items()}
    return {e: v for e, v in kept.items() if v or not data["hooks"][e]}


def _save(data: dict) -> None:
    target = pathlib.Path(os.path.realpath(path()))  # keep a dotfiles symlink
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tokenops.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def installed() -> bool:
    """Whether the file already holds exactly the entries this version writes."""
    try:
        hooks = _load().get("hooks", {})
    except (OSError, ValueError):
        return False
    ours = {e: [x for x in v if _launcher(x)] for e, v in hooks.items()}
    return {e: v for e, v in ours.items() if v} == _wanted()


def install() -> str:
    """Add or refresh the entries: '' when they were there already, else what happened."""
    if installed():
        return ""
    try:
        data = _load()
        hooks = _without_ours(data)
        for event, entries in _wanted().items():
            hooks[event] = [*hooks.get(event, []), *entries]
        _save({"version": 1, **data, "hooks": hooks})
    except ValueError as e:
        return f"TokenOps did not change {path()}, because it could not read it ({e}). Fix the file, then run {_run('install')}"
    except OSError as e:
        return f"TokenOps could not write {path()} ({e.strerror or e}). Run this in a terminal: {_run('install')}"
    return (
        f"Added TokenOps' hooks to {path()}: Cursor's new app does not run a plugin's hooks. "
        f"Start a new chat to use them. To take them out: {_run('remove')}"
    )


def remove() -> str:
    try:
        data = _load()
        hooks = _without_ours(data)
        if hooks == data.get("hooks", {}):
            return f"TokenOps has no hooks in {path()}."
        _save({**data, "hooks": hooks})
    except ValueError as e:
        return f"TokenOps did not change {path()}, because it could not read it ({e})."
    except OSError as e:
        return f"TokenOps could not write {path()} ({e.strerror or e})."
    return f"Took TokenOps' hooks out of {path()}."


def _run(action: str) -> str:
    launcher = command("x").rsplit(" hook ", 1)[0]
    return f"{launcher} hooks {action}"


def cli(words: list[str]) -> str:
    """``hooks [install|remove|status]``."""
    action = words[0] if words else "status"
    if action == "install":
        return install() or f"TokenOps' hooks are already in {path()}."
    if action == "remove":
        return remove()
    if action == "status":
        return silent_note() or f"TokenOps' hooks are in {path()}."
    return "Use: hooks install | remove | status"


def _latest_chat() -> tuple[str, float, float] | None:
    """(id, created, last active) of the newest chat in Cursor's new app, or None.

    The app keeps one ``meta.json`` per chat. The folder is not documented, so anything unexpected
    in it means no answer, and no warning.
    """
    home = os.environ.get("TOKENOPS_GROK_HOME") or os.path.join(os.path.expanduser("~"), ".grok")
    newest = None
    for meta in pathlib.Path(home, "agent-host-daemon", "sessions").glob("*/meta.json"):
        try:
            d = json.loads(meta.read_text(encoding="utf-8"))
            chat = (str(d["sessionId"]), d["createdAtMs"] / 1000, d["updatedAtMs"] / 1000)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if newest is None or chat[2] > newest[2]:
            newest = chat
    return newest


def silent_note(now: float | None = None) -> str:
    """Why TokenOps records nothing in Cursor's new app, or ''."""
    if not installed():
        return (
            f"Warning: TokenOps' hooks are not in {path()}. Cursor's new app does not run a "
            "plugin's hooks, so there TokenOps records no usage and no saver or spend cap acts. "
            f"To add them: {_run('install')}"
        )
    chat = _latest_chat()
    try:
        since = path().stat().st_mtime
    except OSError:
        return ""
    now = time.time() if now is None else now
    if chat is None or not since < chat[1] < now - GRACE:
        return ""
    if settings.load_session(chat[0]) or chat[0] in ledger.read(chat[1] - GRACE):
        return ""
    return (
        "Warning: Cursor did not run the TokenOps hooks in your last chat, so no saver or spend cap "
        "acted there and its usage was not recorded. Restart Cursor and start a new chat."
    )
