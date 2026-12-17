"""opencode hook entry point: ``tokenops_hook.py <EventName>``, payload on stdin. Fails open."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    try:
        from tokenops_core.hookrun import run
        from tokenops_opencode.hooks import HANDLERS

        run(sys.argv[1] if len(sys.argv) > 1 else "", HANDLERS)
    except Exception:  # noqa: BLE001 - fail open, even on a broken install
        pass
    sys.exit(0)
