from __future__ import annotations

from tokenops.capabilities.dispatch_guard import check_governed_dispatch
from tokenops.providers.types import ModelResponse


def complete(
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    max_output_tokens: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    extra_body: dict | None = None,
    extra_headers: dict | None = None,
) -> ModelResponse:
    """Raw, ungoverned model dispatch.

    Prefer passing this as ``dispatch=`` to :func:`tokenops.capabilities.wrap_complete`
    (or wrapping it with Chronicle ``wrap_llm``). Under ``tokenops_run(..., strict=True)``,
    calling this directly raises :class:`~tokenops.capabilities.dispatch_guard.UngovernedDispatchError`.
    """
    check_governed_dispatch("complete", wrapper="wrap_complete")
    # Import the provider module lazily so an unused provider's SDK is never a hard
    # dependency (e.g. running OpenAI-only without the anthropic package installed).
    if provider == "anthropic":
        from tokenops.providers import anthropic

        # Anthropic has no frequency/presence penalty knobs; only the cap applies.
        return anthropic.messages(
            model=model, messages=messages, max_output_tokens=max_output_tokens
        )
    from tokenops.providers import openai

    return openai.chat(
        model=model,
        messages=messages,
        provider=provider,
        max_output_tokens=max_output_tokens,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        extra_body=extra_body,
        extra_headers=extra_headers,
    )


def stream_complete(
    provider,
    model,
    messages,
    *,
    max_output_tokens=None,
    frequency_penalty=None,
    presence_penalty=None,
    extra_body=None,
    extra_headers=None,
):
    """Raw, ungoverned streaming dispatch yielding visible output text chunks.

    Used as ``stream_dispatch=`` for :func:`tokenops.capabilities.wrap_stream` (CANCEL actuator).
    Under ``tokenops_run(..., strict=True)``, calling this directly raises
    :class:`~tokenops.capabilities.dispatch_guard.UngovernedDispatchError` immediately before iteration.

    Only OpenAI streaming is implemented; other providers fall back to a single chunk so the
    streaming wrap still functions (CANCEL simply has nothing to tear down)."""
    check_governed_dispatch("stream_complete", wrapper="wrap_stream")
    return _iter_stream_complete(
        provider,
        model,
        messages,
        max_output_tokens=max_output_tokens,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        extra_body=extra_body,
        extra_headers=extra_headers,
    )


def _iter_stream_complete(
    provider,
    model,
    messages,
    *,
    max_output_tokens=None,
    frequency_penalty=None,
    presence_penalty=None,
    extra_body=None,
    extra_headers=None,
):
    if provider == "anthropic":
        from tokenops.providers import anthropic

        resp = anthropic.messages(
            model=model, messages=messages, max_output_tokens=max_output_tokens
        )
        yield resp.content
        return
    from tokenops.providers import openai

    yield from openai.stream_chat(
        model,
        messages,
        max_output_tokens=max_output_tokens,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        extra_body=extra_body,
        extra_headers=extra_headers,
    )
