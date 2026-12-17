"""One model response's usage, in the shape every surface reader produces."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Response:
    model: str
    usage: dict  # see the package docstring for the keys
    speed: str | None
    sidechain: bool  # made by a subagent
    ts: str | None = None
