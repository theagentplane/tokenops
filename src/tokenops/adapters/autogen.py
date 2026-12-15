"""AutoGen (autogen-core 0.4+): a ``ChatCompletionClient`` that checks the run's budget first.

    from autogen_ext.models.openai import OpenAIChatCompletionClient
    from tokenops.adapters.autogen import GovernedChatCompletionClient

    with tokenops_run(config=GOVERNANCE, service="team", provider="openai",
                      model="gpt-4o") as bound:
        client = GovernedChatCompletionClient(
            OpenAIChatCompletionClient(model="gpt-4o"), bound, model="gpt-4o")
        agent = AssistantAgent("writer", model_client=client)

Every agent that shares ``client`` shares the run's budget. Tools and JSON output pass through.
Streaming (``create_stream``) is refused rather than left ungoverned.
Requires ``pip install "agent-tokenops[autogen]"``.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping, Sequence
from typing import Any

from autogen_core.models import ChatCompletionClient, ModelInfo, RequestUsage

from tokenops.adapters.delegate import GovernedCalls, text_messages
from tokenops.providers.types import ModelResponse


class GovernedChatCompletionClient(ChatCompletionClient):
    """Wraps another ``ChatCompletionClient``; every ``create`` is governed."""

    def __init__(
        self,
        inner: ChatCompletionClient,
        bound: Any,
        *,
        model: str,
        provider: str = "openai",
        service: str = "agent",
    ) -> None:
        self.inner = inner
        self.calls = GovernedCalls(bound, provider=provider, model=model, service=service)

    async def create(self, messages: Sequence[Any], **kwargs: Any) -> Any:
        async def run() -> tuple[Any, ModelResponse]:
            result = await self.inner.create(messages, **kwargs)
            return result, ModelResponse(
                content=str(result.content),
                input_tokens=result.usage.prompt_tokens,
                output_tokens=result.usage.completion_tokens,
            )

        return await self.calls.acall(text_messages(messages), run)

    def create_stream(self, messages: Sequence[Any], **kwargs: Any) -> AsyncGenerator[Any, None]:
        raise NotImplementedError(
            "TokenOps governs create, not create_stream: turn off model_client_stream"
        )

    async def close(self) -> None:
        await self.inner.close()

    def actual_usage(self) -> RequestUsage:
        return self.inner.actual_usage()

    def total_usage(self) -> RequestUsage:
        return self.inner.total_usage()

    def count_tokens(self, messages: Sequence[Any], **kwargs: Any) -> int:
        return self.inner.count_tokens(messages, **kwargs)

    def remaining_tokens(self, messages: Sequence[Any], **kwargs: Any) -> int:
        return self.inner.remaining_tokens(messages, **kwargs)

    @property
    def capabilities(self) -> Mapping[str, Any]:  # type: ignore[override]
        return self.inner.capabilities

    @property
    def model_info(self) -> ModelInfo:
        return self.inner.model_info
