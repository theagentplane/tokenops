"""Codex hook entry point. Fail open so a TokenOps error never blocks Codex."""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def main() -> None:
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        from tokenops_codex import rtk, usage

        payload = json.load(sys.stdin)
        handlers = {
            "SessionStart": usage.start_session,
            "UserPromptSubmit": usage.prompt,
            "PostModelRequest": usage.model_request,
            "PostToolUse": usage.tool_result,
        }
        if event == "PreToolUse":
            result = rtk.rewrite_payload(payload)
            if result:
                sys.stdout.write(json.dumps(result))
        elif event in handlers:
            handlers[event](payload)
    except Exception as error:  # noqa: BLE001 - plugin must fail open
        if os.environ.get("TOKENOPS_DEBUG"):
            try:
                from tokenops_codex.store import data_dir

                with (data_dir() / "hook-errors.log").open("a", encoding="utf-8") as stream:
                    stream.write(f"{event}: {type(error).__name__}\n")
            except OSError:
                pass


if __name__ == "__main__":
    main()
