"""Settings and per-session state: the shared core's (``tokenops_core.settings``), re-exported.

Claude Code gives the plugin ``$CLAUDE_PLUGIN_DATA``; without it the folder is
``~/.tokenops/claude-code``.
"""

from tokenops_core.settings import (
    all_sessions,
    data_dir,
    load_config,
    load_session,
    save_config,
    save_session,
)

__all__ = [
    "all_sessions",
    "data_dir",
    "load_config",
    "load_session",
    "save_config",
    "save_session",
]
