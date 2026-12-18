"""Run one hook: read the agent's JSON payload on stdin, call the handler, print its answer.

Fails open: any error prints nothing and exits 0, so TokenOps can never break a session.
``TOKENOPS_DEBUG=1`` logs errors to ``hook-errors.log`` in the plugin's data folder.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable


def run(event: str, handlers: dict[str, Callable[[dict], dict | None]]) -> None:
    try:
        handler = handlers.get(event)
        if handler is None:
            return
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
        out = handler(json.loads(raw) if raw.strip() else {})
        if out:
            sys.stdout.write(json.dumps(out))
    except Exception as e:  # noqa: BLE001 - fail open
        if os.environ.get("TOKENOPS_DEBUG"):
            from .settings import data_dir

            with open(data_dir() / "hook-errors.log", "a", encoding="utf-8") as f:
                f.write(f"{event}: {type(e).__name__}: {e}\n")
