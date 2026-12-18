"""Copilot CLI hook entry point: ``tokenops_hook.py <eventName>``, payload on stdin. Fails open.

Copilot CLI denies a tool when a ``preToolUse`` command hook exits non-zero, so this always
exits 0, even on a broken install.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    try:
        from tokenops_copilot.hooks import HANDLERS
        from tokenops_core.hookrun import run

        run(sys.argv[1] if len(sys.argv) > 1 else "", HANDLERS)
    except Exception:  # noqa: BLE001 - fail open, even on a broken install
        pass
    sys.exit(0)
