"""What the ``mcp`` saver decided, per project: ``mcp.json`` in TokenOps' own data folder.

Each project (its git root, or the folder) and ``global`` hold the same three things:

* ``off``: what TokenOps switched off, when, why, and how to undo it.
* ``snooze``: servers you turned back on, and until when TokenOps leaves them alone.
* ``back_on``: every time you turned one back on, and how (``restore`` or the agent itself).

An agent whose documented switch covers every project keeps its decisions under ``global``.
A lookup for a project reads the project first, then ``global``.
"""

from __future__ import annotations

import os
import time

from . import overhead, settings

FILE = "mcp.json"
GLOBAL = "global"
SNOOZE_DAYS = 14  # after you turn a server back on, TokenOps leaves it alone this long
DAY = 86400


def git_root(cwd: str) -> str:
    """The repository ``cwd`` is in, or ''."""
    at = os.path.abspath(cwd)
    while True:
        if os.path.exists(os.path.join(at, ".git")):  # a file in a worktree
            return at
        up = os.path.dirname(at)
        if up == at:
            return ""
        at = up


def project(cwd: str | None) -> str:
    """The folder a decision belongs to: the git root, else the folder; '' for the home folder,
    whose agent settings are the global ones."""
    if not cwd:
        return ""
    root = git_root(cwd) or os.path.abspath(cwd)
    home = os.path.abspath(os.path.expanduser("~"))
    return "" if same_path(root, home) else root


def same_path(a: str, b: str) -> bool:
    return _key(a) == _key(b)


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


class Store:
    """The decisions file, read once; ``save`` writes it back."""

    def __init__(self) -> None:
        data = settings.read_json(FILE)
        self.data: dict = data if isinstance(data, dict) else {}

    def save(self) -> None:
        settings.write_json(FILE, self.data)

    def at(self, scope: str) -> dict:
        """The entry for ``scope``: a project folder, or ``GLOBAL``."""
        if scope in ("", GLOBAL):
            entry = self.data.setdefault(GLOBAL, {})
        else:
            entry = self.data.setdefault("projects", {}).setdefault(_key(scope), {})
        entry.setdefault("off", [])
        entry.setdefault("snooze", {})
        entry.setdefault("back_on", [])
        return entry

    def scopes(self, where: str) -> list[str]:
        return [where, GLOBAL] if where else [GLOBAL]

    def off(self, where: str) -> list[tuple[str, dict]]:
        """(scope, record) for everything switched off that applies in this project."""
        return [(scope, rec) for scope in self.scopes(where) for rec in self.at(scope)["off"]]

    def add(self, scope: str, rec: dict) -> None:
        self.at(scope)["off"].append(rec)

    def drop(self, scope: str, rec: dict) -> None:
        entry = self.at(scope)
        entry["off"] = [r for r in entry["off"] if r is not rec]
        # the file or keys TokenOps made for this one now belong to the next one in them, so the
        # last restore still removes them
        for other in entry["off"]:
            if other.get("file") != rec.get("file"):
                continue
            other["new_file"] = other.get("new_file") or rec.get("new_file")
            if rec.get("op") == "add" and other.get("path") == rec.get("path"):
                other["created"] = max(other.get("created", 0), rec.get("created", 0))

    def back_on(self, scope: str, rec: dict, how: str, now: float | None = None) -> None:
        """You turned ``rec``'s server back on: drop the record and leave the server alone."""
        now = time.time() if now is None else now
        self.drop(scope, rec)
        entry = self.at(scope)
        entry["back_on"].append({"server": rec["server"], "at": now, "how": how})
        until = {"until": now + SNOOZE_DAYS * DAY, "label": rec.get("label") or rec["server"]}
        for name in (rec["server"], *rec.get("aliases", ())):
            entry["snooze"][overhead.key(name)] = until

    def snoozed(self, where: str, names: list[str], now: float | None = None) -> float:
        """Until when a server with any of ``names`` is left alone, or 0."""
        now = time.time() if now is None else now
        keys = {overhead.key(n) for n in names} | {overhead.same(n) for n in names}
        ends = [
            s["until"]
            for scope in self.scopes(where)
            for k, s in self.at(scope)["snooze"].items()
            if k in keys or overhead.same(k) in keys
        ]
        return max((e for e in ends if e > now), default=0.0)

    def left_alone(self, where: str, now: float | None = None) -> dict[str, float]:
        """Label: until when, for every server you turned back on lately."""
        now = time.time() if now is None else now
        return {
            s["label"]: s["until"]
            for scope in self.scopes(where)
            for s in self.at(scope)["snooze"].values()
            if s["until"] > now
        }

    def first_time(self, where: str) -> bool:
        """True once per project: the first switch-off there gets the long notice."""
        entry = self.at(where or GLOBAL)
        first = not entry.get("noticed")
        entry["noticed"] = True
        return first
