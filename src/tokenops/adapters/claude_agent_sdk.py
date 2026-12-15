"""Claude Agent SDK: stop a Claude agent once its run is out of budget.

The Claude Agent SDK makes its model calls inside the Claude Code process, so TokenOps cannot
check a call before it is sent. :class:`RunBudget` does the next best thing: it records every
assistant turn's tokens in the run's ledger as it arrives and, once the budget is spent, denies
the next tool call and raises ``Halt`` so you can stop the session. A run can therefore overshoot
by at most one model turn.

    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient
    from tokenops.adapters.claude_agent_sdk import RunBudget

    with tokenops_run(config=GOVERNANCE, service="coder", provider="anthropic",
                      model="claude-sonnet-5-5") as bound:
        budget = RunBudget(bound, model="claude-sonnet-5-5")
        options = ClaudeAgentOptions(hooks=budget.hooks())
        async with ClaudeSDKClient(options) as client:
            await client.query("...")
            try:
                async for message in client.receive_response():
                    budget.observe(message)      # raises Halt when the run is out
            except Halt:
                await client.interrupt()

Requires ``pip install "agent-tokenops[claude-agent-sdk]"``.
"""

from __future__ import annotations

from typing import Any

from claude_agent_sdk import AssistantMessage, HookMatcher

from tokenops.adapters.delegate import GovernedCalls
from tokenops.framework import Halt
from tokenops.providers.types import ModelResponse


def _get(usage: Any, key: str) -> int:
    value = usage.get(key) if isinstance(usage, dict) else getattr(usage, key, 0)
    return int(value or 0)


class RunBudget:
    """Feeds a Claude agent's turns into the run's ledger and stops it when the budget is spent."""

    def __init__(self, bound: Any, *, model: str, service: str = "agent") -> None:
        self.calls = GovernedCalls(bound, provider="anthropic", model=model, service=service)
        self.halted: Halt | None = None
        self._seen: set[str] = set()

    def observe(self, message: Any) -> None:
        """Record an assistant turn's tokens. Raises ``Halt`` once the run is out of budget."""
        if self.halted:
            raise self.halted
        if not isinstance(message, AssistantMessage) or not message.usage:
            return
        # One model response can arrive as several messages (one per content block).
        key = message.message_id or ""
        if key and key in self._seen:
            return
        self._seen.add(key)
        u = message.usage
        read = _get(u, "cache_read_input_tokens")
        usage = ModelResponse(
            content="",
            input_tokens=_get(u, "input_tokens") + _get(u, "cache_creation_input_tokens") + read,
            output_tokens=_get(u, "output_tokens"),
            cached_tokens=read,
        )
        try:
            self.calls.call([], lambda: (message, usage))
        except Halt as stop:
            self.halted = stop
            raise

    def hooks(self) -> dict[str, list[Any]]:
        """``ClaudeAgentOptions(hooks=...)``: denies every tool call once the run has halted."""

        async def deny_when_halted(_input: Any, _tool_use_id: Any, _context: Any) -> dict:
            if not self.halted:
                return {}
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": f"TokenOps: run out of budget ({self.halted})",
                }
            }

        return {"PreToolUse": [HookMatcher(hooks=[deny_when_halted])]}
