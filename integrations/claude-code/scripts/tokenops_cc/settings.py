"""Settings and per-session state: the shared core's (``tokenops_core.settings``), re-exported.

The folder is ``~/.tokenops/claude-code``, which the hooks and the commands both reach;
``$CLAUDE_PLUGIN_DATA`` is only given to hooks.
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
