"""Antigravity hook entry point: ``tokenops_hook.py <EventName>``, payload on stdin.

Fails open, and always prints a JSON object: agy parses hook output strictly.
"""

import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    out = io.StringIO()
    try:
        from tokenops_agy.hooks import HANDLERS
        from tokenops_core.hookrun import run

        with contextlib.redirect_stdout(out):
            run(sys.argv[1] if len(sys.argv) > 1 else "", HANDLERS)
    except Exception:  # noqa: BLE001 - fail open, even on a broken install
        out = io.StringIO()
    sys.stdout.write(out.getvalue() or "{}")
    sys.exit(0)
