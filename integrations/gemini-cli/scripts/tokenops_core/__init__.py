"""TokenOps doctor core: the surface-neutral half of every coding-agent plugin (stdlib only).

Each plugin (Claude Code, Codex, Gemini CLI, Antigravity) reads its own agent's logs into the
usage shape below, calls ``surface.use()`` once with its profile, and reuses everything else:
prices, cost by cause, the report, the resume guard, smart RTK, the savers' settings and their evaluation.

This folder is the source. ``scripts/sync-agent-plugins.py`` copies it into each plugin, because
an agent installs only the plugin's own folder (ADR 0009, ADR 0013). Never edit a copy.

Usage dict (Anthropic's shape, the most detailed of the providers): ``input_tokens`` (input not
read from the cache), ``cache_read_input_tokens``, ``cache_creation`` with
``ephemeral_5m_input_tokens`` and ``ephemeral_1h_input_tokens``, and ``output_tokens``
(reasoning included).
"""
