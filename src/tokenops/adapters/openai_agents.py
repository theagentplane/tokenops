"""OpenAI Agents SDK: a ``Model`` that checks the run's budget before every call.

    from agents import Agent, Runner
    from agents.models.openai_provider import OpenAIProvider
    from tokenops.adapters.openai_agents import GovernedModel

    with tokenops_run(config=GOVERNANCE, service="my-agent", provider="openai",
                      model="gpt-4o") as bound:
        model = GovernedModel(OpenAIProvider().get_model("gpt-4o"), bound, model="gpt-4o")
        agent = Agent(name="researcher", instructions="...", model=model)
        await Runner.run(agent, "...")      # raises Halt once the run is out of budget

Tools, handoffs and structured output pass through unchanged. Streaming (``Runner.run_streamed``)
is refused rather than left ungoverned. Requires ``pip install "agent-tokenops[openai-agents]"``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from agents.models.interface import Model

from tokenops.adapters.delegate import GovernedCalls, text_messages
from tokenops.providers.types import ModelResponse


class GovernedModel(Model):
    """Wraps another Agents SDK ``Model``; every ``get_response`` is governed."""

    def __init__(
        self,
        inner: Model,
        bound: Any,
        *,
        model: str,
        provider: str = "openai",
        service: str = "agent",
    ) -> None:
        self.inner = inner
        self.calls = GovernedCalls(bound, provider=provider, model=model, service=service)

    async def get_response(
        self, system_instructions: str | None, input: Any, *args: Any, **kwargs: Any
    ) -> Any:
        messages = [{"role": "system", "content": system_instructions or ""}]
        messages += text_messages(input)

        async def run() -> tuple[Any, ModelResponse]:
            response = await self.inner.get_response(system_instructions, input, *args, **kwargs)
            usage = response.usage
            cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
            return response, ModelResponse(
                content=str(response.output),
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cached_tokens=cached,
            )

        return await self.calls.acall(messages, run)

    def stream_response(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        raise NotImplementedError(
            "TokenOps governs Runner.run, not Runner.run_streamed: use Runner.run with this model"
        )
