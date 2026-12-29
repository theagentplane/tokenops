"""Cursor hook entry point: ``tokenops_hook.py <hook_event_name> [user]``, payload on stdin.

``user``: run from ``~/.cursor/hooks.json``. Without it the plugin's own hooks run it, which do
nothing for an event that file covers (``user_hooks``), so the classic editor never counts twice.

Fails open: Cursor blocks the action when a permission hook prints invalid JSON or exits 2, so this always
exits 0 and prints either nothing or one JSON answer, even on a broken install.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    try:
        from tokenops_core.hookrun import run
        from tokenops_cursor import user_hooks
        from tokenops_cursor.hooks import HANDLERS

        event = sys.argv[1] if len(sys.argv) > 1 else ""
        if user_hooks.SOURCE in sys.argv[2:] or not user_hooks.covers(event):
            run(event, HANDLERS)
    except Exception:  # noqa: BLE001 - fail open, even on a broken install
        pass
    sys.exit(0)
