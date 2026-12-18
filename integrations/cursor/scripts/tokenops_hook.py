"""Cursor hook entry point: ``tokenops_hook.py <hook_event_name>``, payload on stdin. Fails open.

Cursor blocks the action when a permission hook prints invalid JSON or exits 2, so this always
exits 0 and prints either nothing or one JSON answer, even on a broken install.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    try:
        from tokenops_core.hookrun import run
        from tokenops_cursor.hooks import HANDLERS

        run(sys.argv[1] if len(sys.argv) > 1 else "", HANDLERS)
    except Exception:  # noqa: BLE001 - fail open, even on a broken install
        pass
    sys.exit(0)
