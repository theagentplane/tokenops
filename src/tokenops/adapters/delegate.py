"""Govern a framework's own model object by delegating each call through ``wrap_complete``.

Agent frameworks (OpenAI Agents SDK, AutoGen, CrewAI) call their model through an object they
own, with tools, handoffs and structured output that TokenOps' text-only ``complete`` shape cannot
carry. :class:`GovernedCalls` keeps the framework's call untouched: it runs the governor's
pre-call check, lets the framework make the real call, and reports that call's tokens to the
ledger. A run that is out of budget raises ``Halt`` before the next call is made.

What this does not do: apply steering that rewrites the request (model swap, output cap, injected
guidance, compaction). Those need the framework's request in TokenOps' shape; only halting and
accounting apply here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from tokenops.capabilities import wrap_complete
from tokenops.providers.types import ModelResponse

#: One framework call: run it and return (framework result, tokens for the ledger).
RunFn = Callable[[], "tuple[Any, ModelResponse]"]
AsyncRunFn = Callable[[], Awaitable["tuple[Any, ModelResponse]"]]


@dataclass
class _Pending:
    run: RunFn
    result: Any = field(default=None)


_pending: ContextVar[_Pending] = ContextVar("tokenops_adapter_pending")


def _dispatch(_provider: str, _model: str, _messages: Any, **_kwargs: Any) -> ModelResponse:
    pending = _pending.get()
    pending.result, usage = pending.run()
    return usage


class GovernedCalls:
    """Pre-call check and spend accounting for one run's model calls, made by someone else."""

    def __init__(self, bound: Any, *, provider: str, model: str, service: str = "agent") -> None:
        self.provider = provider
        self.model = model
        self._governed = wrap_complete(
            bound.governor,
            bound.controls,
            bound.attr,
            provider=provider,
            model=model,
            dispatch=_dispatch,
            service=service,
        )

    def call(self, messages: list[dict[str, str]], run: RunFn) -> Any:
        """Check the budget, run the framework's call, record its tokens, return its result.

        ``messages`` is only used to estimate the input size for the pre-call check.
        """
        pending = _Pending(run)
        token = _pending.set(pending)
        try:
            self._governed(self.provider, self.model, messages)
        finally:
            _pending.reset(token)
        return pending.result

    async def acall(self, messages: list[dict[str, str]], run: AsyncRunFn) -> Any:
        """Async form: governance runs in a worker thread, the framework's call on this loop."""
        loop = asyncio.get_running_loop()

        def run_on_loop() -> tuple[Any, ModelResponse]:
            return asyncio.run_coroutine_threadsafe(run(), loop).result()

        return await asyncio.to_thread(self.call, messages, run_on_loop)


def text_messages(items: Any) -> list[dict[str, str]]:
    """A rough ``[{"role", "content"}]`` view of any message list, for the input estimate."""
    if isinstance(items, str):
        return [{"role": "user", "content": items}]
    out = []
    for item in items or []:
        role = getattr(item, "role", None) or getattr(item, "source", None) or "user"
        content = getattr(item, "content", None)
        if isinstance(item, dict):
            role = item.get("role", role)
            content = item.get("content", content)
        out.append({"role": str(role), "content": str(content if content is not None else item)})
    return out
