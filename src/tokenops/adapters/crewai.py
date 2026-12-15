"""CrewAI: an ``LLM`` that checks the run's budget before every call.

    from crewai import LLM, Agent, Crew
    from tokenops.adapters.crewai import GovernedLLM

    with tokenops_run(config=GOVERNANCE, service="crew", provider="openai",
                      model="gpt-4o") as bound:
        llm = GovernedLLM(LLM(model="gpt-4o"), bound)
        crew = Crew(agents=[Agent(..., llm=llm), Agent(..., llm=llm)], tasks=[...])
        crew.kickoff()                      # raises Halt once the crew is out of budget

Give every agent in the crew the same ``GovernedLLM`` and the whole crew shares one budget.
Tokens are read from the wrapped LLM's own usage counter.
Requires ``pip install "agent-tokenops[crewai]"``.
"""

from __future__ import annotations

from typing import Any

from crewai.llms.base_llm import BaseLLM

from tokenops.adapters.delegate import GovernedCalls, text_messages
from tokenops.providers.types import ModelResponse


def _usage(llm: BaseLLM) -> tuple[int, int, int]:
    u = llm.get_token_usage_summary()
    return u.prompt_tokens, u.completion_tokens, u.cached_prompt_tokens


class GovernedLLM(BaseLLM):
    """Wraps another CrewAI LLM; every ``call`` is governed."""

    def __init__(
        self,
        inner: BaseLLM,
        bound: Any,
        *,
        provider: str = "openai",
        service: str = "crew",
    ) -> None:
        super().__init__(model=inner.model, temperature=getattr(inner, "temperature", None))
        self.inner = inner
        self.calls = GovernedCalls(bound, provider=provider, model=inner.model, service=service)

    def call(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        def run() -> tuple[Any, ModelResponse]:
            before = _usage(self.inner)
            result = self.inner.call(messages, *args, **kwargs)
            after = _usage(self.inner)
            inp, out, cached = (a - b for a, b in zip(after, before))
            return result, ModelResponse(
                content=str(result), input_tokens=inp, output_tokens=out, cached_tokens=cached
            )

        return self.calls.call(text_messages(messages), run)

    def supports_function_calling(self) -> bool:
        return self.inner.supports_function_calling()

    def supports_stop_words(self) -> bool:
        return self.inner.supports_stop_words()

    def get_context_window_size(self) -> int:
        return self.inner.get_context_window_size()
