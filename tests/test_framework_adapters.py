"""The framework adapters pass the framework's own result through and halt an over-budget run."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from tokenops import tokenops_run
from tokenops.framework import Halt

# Each fake call costs ~$0.07 on gpt-4o (20k in, 2k out); the cap allows a few, not ten.
GOVERNANCE = {
    "governance": {
        "budgets": [{"id": "cap", "limit_micros": 200_000, "dimension": "trace"}],
        "policies": {
            "cost_budget": {"budget": "cap"},
            "pre_call_worst_case": {"budget": "cap"},
        },
    }
}


def _run(provider: str = "openai", model: str = "gpt-4o") -> Any:
    return tokenops_run(
        config=GOVERNANCE, service="t", intent="test", provider=provider, model=model
    )


def _calls_until_halt(make_call: Any, limit: int = 10) -> int:
    for made in range(limit):
        try:
            make_call()
        except Halt:
            return made
    return limit


def test_openai_agents_model_halts_and_passes_result_through():
    agents = pytest.importorskip("agents")
    from agents.items import ModelResponse as AgentsResponse
    from agents.usage import Usage

    from tokenops.adapters.openai_agents import GovernedModel

    class Fake(agents.models.interface.Model):
        calls = 0

        async def get_response(self, *args: Any, **kwargs: Any) -> AgentsResponse:
            Fake.calls += 1
            usage = Usage(requests=1, input_tokens=20_000, output_tokens=2_000)
            return AgentsResponse(output=[], usage=usage, response_id="r")

        def stream_response(self, *args: Any, **kwargs: Any) -> Any:
            raise NotImplementedError

    with _run() as bound:
        model = GovernedModel(Fake(), bound, model="gpt-4o")

        def call() -> None:
            out = asyncio.run(
                model.get_response(
                    "sys",
                    "hi",
                    None,
                    [],
                    None,
                    [],
                    None,
                    previous_response_id=None,
                    conversation_id=None,
                    prompt=None,
                )
            )
            assert out.response_id == "r"

        made = _calls_until_halt(call)
    assert 0 < made < 10 and Fake.calls == made + 1  # the call that crosses the cap is made


def test_autogen_client_halts_and_passes_result_through():
    pytest.importorskip("autogen_core")
    from autogen_core.models import CreateResult, RequestUsage, UserMessage

    from tokenops.adapters.autogen import GovernedChatCompletionClient

    class Fake:
        calls = 0

        async def create(self, messages: Any, **kwargs: Any) -> CreateResult:
            Fake.calls += 1
            usage = RequestUsage(prompt_tokens=20_000, completion_tokens=2_000)
            return CreateResult(finish_reason="stop", content="ok", usage=usage, cached=False)

    with _run() as bound:
        client = GovernedChatCompletionClient(Fake(), bound, model="gpt-4o")  # type: ignore[arg-type]

        def call() -> None:
            out = asyncio.run(client.create([UserMessage(content="hi", source="user")]))
            assert out.content == "ok"

        made = _calls_until_halt(call)
    assert 0 < made < 10 and Fake.calls == made + 1  # the call that crosses the cap is made


def test_crewai_llm_halts_and_reads_usage_from_the_wrapped_llm():
    pytest.importorskip("crewai")
    from crewai.llms.base_llm import BaseLLM

    from tokenops.adapters.crewai import GovernedLLM

    class Fake(BaseLLM):
        calls = 0

        def call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            Fake.calls += 1
            self._track_token_usage_internal({"prompt_tokens": 20_000, "completion_tokens": 2_000})
            return "ok"

    with _run() as bound:
        llm = GovernedLLM(Fake(model="gpt-4o"), bound)
        made = _calls_until_halt(lambda: llm.call("hi"))
    assert 0 < made < 10 and Fake.calls == made + 1  # the call that crosses the cap is made
