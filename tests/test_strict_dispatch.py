"""Tests for strict (fail-closed) dispatch enforcement under tokenops_run (issue #109)."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from chronicle import boundary, wrap_llm
from examples.agents.types import Finding
from examples.app_config import (
    AgentServerConfig,
    PlannerServerConfig,
    ResearcherServerConfig,
    SummarizeServerConfig,
    WriterServerConfig,
)

from tokenops import UngovernedDispatchError, tokenops_run
from tokenops.capabilities import wrap_complete, wrap_stream
from tokenops.capabilities.dispatch_guard import clear_dispatch_guard, is_strict_dispatch
from tokenops.framework.context import clear
from tokenops.providers import complete, stream_complete
from tokenops.providers import openai as openai_module
from tokenops.providers.types import ModelResponse

REPO_ROOT = Path(__file__).resolve().parent.parent

CONFIG = {
    "governance": {
        "budgets": [{"id": "run_llm_cap", "limit_micros": 1_000_000, "dimension": "trace"}],
        "policies": {"step_cap": {"max_steps": 5}},
    }
}

MESSAGES = [{"role": "user", "content": "hi"}]


def _load_module(rel_path: str, module_name: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _clean():
    clear()
    clear_dispatch_guard()
    yield
    clear()
    clear_dispatch_guard()


@pytest.fixture
def fake_openai(monkeypatch):
    calls: list[dict] = []

    class _Client:
        def __init__(self, **_kw) -> None:
            def _create(**kw):
                calls.append(kw)
                if kw.get("stream"):
                    return iter(
                        [
                            SimpleNamespace(
                                choices=[SimpleNamespace(delta=SimpleNamespace(content="ok"))]
                            )
                        ]
                    )
                return SimpleNamespace(
                    usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2),
                    choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                )

            self.chat = SimpleNamespace(completions=SimpleNamespace(create=_create))

    monkeypatch.setattr(openai_module, "OpenAI", _Client)
    return calls


def test_strict_mode_rejects_raw_complete(fake_openai):
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        assert is_strict_dispatch() is True
        with pytest.raises(UngovernedDispatchError, match="wrap_complete"):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert is_strict_dispatch() is False
    assert fake_openai == []


def test_strict_mode_rejects_raw_stream_complete_eagerly(fake_openai):
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        # Must raise immediately on call, not lazily when iterating the generator.
        with pytest.raises(UngovernedDispatchError, match="wrap_stream"):
            stream_complete("openai", "gpt-4o-mini", MESSAGES)
    assert fake_openai == []


def test_strict_mode_allows_wrap_complete(fake_openai):
    with tokenops_run(config=CONFIG, service="planner", strict=True) as bound:
        governed = wrap_complete(
            bound.governor,
            bound.controls,
            bound.attr,
            provider="openai",
            model="gpt-4o-mini",
            dispatch=complete,
            service="planner",
        )
        resp = governed("openai", "gpt-4o-mini", MESSAGES)
        assert isinstance(resp, ModelResponse)
        assert resp.content == "ok"
        assert len(fake_openai) == 1
        # Leaving wrap_complete restores fail-closed enforcement.
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert len(fake_openai) == 1


def test_strict_mode_allows_wrap_stream(fake_openai):
    with tokenops_run(config=CONFIG, service="planner", strict=True) as bound:
        governed = wrap_stream(
            bound.governor,
            bound.controls,
            bound.attr,
            provider="openai",
            model="gpt-4o-mini",
            stream_dispatch=stream_complete,
            service="planner",
        )
        resp = governed("openai", "gpt-4o-mini", MESSAGES)
        assert resp.content == "ok"
        assert len(fake_openai) == 1
        with pytest.raises(UngovernedDispatchError):
            stream_complete("openai", "gpt-4o-mini", MESSAGES)
    assert len(fake_openai) == 1


def test_strict_mode_allows_chronicle_wrap_llm(fake_openai):
    traced = wrap_llm("planner.chat", complete, provider="openai")
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        resp = traced("openai", "gpt-4o-mini", MESSAGES)
        assert isinstance(resp, ModelResponse)
        assert resp.content == "ok"
        # Outside wrap_llm, direct dispatch is still refused.
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert len(fake_openai) == 1


def test_strict_mode_nested_wrap_llm_resets_cleanly(fake_openai):
    inner = wrap_llm("inner.chat", complete, provider="openai")

    def _inner_boom(*_args, **_kwargs):
        raise ValueError("inner boom")

    inner_boom = wrap_llm("inner.boom", _inner_boom, provider="openai")

    def _outer(provider: str, model: str, messages: list[dict[str, str]]) -> ModelResponse:
        inner(provider, model, messages)
        with pytest.raises(ValueError, match="inner boom"):
            inner_boom(provider, model, messages)
        return complete(provider, model, messages)

    outer = wrap_llm("outer.chat", _outer, provider="openai")
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        resp = outer("openai", "gpt-4o-mini", MESSAGES)
        assert resp.content == "ok"
        # After nested wrap_llm exits, strict mode must still refuse raw complete.
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert len(fake_openai) == 2


def test_strict_mode_wrap_llm_calling_tool_boundary(fake_openai):
    @boundary("helper_tool", kind="tool")
    def _tool(x: str) -> str:
        return x.upper()

    def _llm_with_tool(provider: str, model: str, messages: list[dict[str, str]]) -> ModelResponse:
        assert _tool("ok") == "OK"
        return complete(provider, model, messages)

    traced = wrap_llm("planner.chat", _llm_with_tool, provider="openai")
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        resp = traced("openai", "gpt-4o-mini", MESSAGES)
        assert resp.content == "ok"
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert len(fake_openai) == 1


def test_strict_mode_wrap_llm_exception_resets(fake_openai):
    def _boom(*_args, **_kwargs):
        raise ValueError("llm boom")

    traced = wrap_llm("planner.boom", _boom, provider="openai")
    with tokenops_run(config=CONFIG, service="planner", strict=True):
        with pytest.raises(ValueError, match="llm boom"):
            traced("openai", "gpt-4o-mini", MESSAGES)
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert fake_openai == []


def test_strict_mode_propagates_to_asyncio_to_thread(fake_openai):
    async def _run() -> None:
        with tokenops_run(config=CONFIG, service="planner", strict=True) as bound:
            with pytest.raises(UngovernedDispatchError):
                await asyncio.to_thread(complete, "openai", "gpt-4o-mini", MESSAGES)
            governed = wrap_complete(
                bound.governor,
                bound.controls,
                bound.attr,
                provider="openai",
                model="gpt-4o-mini",
                dispatch=complete,
                service="planner",
            )
            resp = await asyncio.to_thread(governed, "openai", "gpt-4o-mini", MESSAGES)
            assert resp.content == "ok"

    asyncio.run(_run())
    assert len(fake_openai) == 1


def test_strict_mode_resets_after_exception_inside_wrap(fake_openai):
    def _boom(*_args, **_kwargs):
        raise ValueError("provider boom")

    with tokenops_run(config=CONFIG, service="planner", strict=True) as bound:
        governed = wrap_complete(
            bound.governor,
            bound.controls,
            bound.attr,
            provider="openai",
            model="gpt-4o-mini",
            dispatch=_boom,
            service="planner",
        )
        with pytest.raises(ValueError, match="provider boom"):
            governed("openai", "gpt-4o-mini", MESSAGES)
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert fake_openai == []


def test_nested_default_scope_does_not_weaken_outer_strict(fake_openai):
    with tokenops_run(config=CONFIG, service="outer", strict=True):
        with tokenops_run(config=CONFIG, service="inner"):
            with pytest.raises(UngovernedDispatchError):
                complete("openai", "gpt-4o-mini", MESSAGES)
        with pytest.raises(UngovernedDispatchError):
            complete("openai", "gpt-4o-mini", MESSAGES)
    assert is_strict_dispatch() is False


def test_standalone_and_non_strict_complete_still_work(fake_openai):
    # Outside tokenops_run.
    resp = complete("openai", "gpt-4o-mini", MESSAGES)
    assert resp.content == "ok"
    # Default tokenops_run (strict=False).
    with tokenops_run(config=CONFIG, service="planner"):
        assert is_strict_dispatch() is False
        resp2 = complete("openai", "gpt-4o-mini", MESSAGES)
        assert resp2.content == "ok"
    assert len(fake_openai) == 2


def test_strict_mode_with_prebuilt_governor(fake_openai):
    with tokenops_run(config=CONFIG, service="outer") as outer:
        with tokenops_run(
            governor=outer.governor,
            controls=outer.controls,
            service="inner",
            open_ledger_run=False,
            strict=True,
        ):
            with pytest.raises(UngovernedDispatchError):
                complete("openai", "gpt-4o-mini", MESSAGES)


def test_example_agents_require_explicit_complete_fn(fake_openai):
    finding = Finding(query="q", snippet="s", completeness=1.0)

    research_mod = _load_module(
        "examples/agents/research/native/agent.py", "_test_research_native_agent"
    )
    with pytest.raises(ValueError, match="complete_fn"):
        research_mod.NativeResearchAgent(AgentServerConfig()).run("task", "healthy")

    summarize_mod = _load_module(
        "examples/agents/summarize/native/agent.py", "_test_summarize_native_agent"
    )
    with pytest.raises(ValueError, match="complete_fn"):
        summarize_mod.NativeSummarizeAgent(SummarizeServerConfig()).run("task", [finding])

    assert fake_openai == []


def test_triad_agents_require_explicit_complete_fn(fake_openai):
    pytest.importorskip("uvicorn")
    finding = Finding(query="q", snippet="s", completeness=1.0)

    planner_mod = _load_module("examples/triad/planner/agent.py", "_test_triad_planner_agent")
    with pytest.raises(ValueError, match="complete_fn"):
        planner_mod.PlannerAgent(PlannerServerConfig()).run("goal")

    researcher_mod = _load_module(
        "examples/triad/researcher/agent.py", "_test_triad_researcher_agent"
    )
    with pytest.raises(ValueError, match="complete_fn"):
        researcher_mod.ResearcherAgent(ResearcherServerConfig()).run("task", ["q"], "healthy")

    writer_mod = _load_module("examples/triad/writer/agent.py", "_test_triad_writer_agent")
    with pytest.raises(ValueError, match="complete_fn"):
        writer_mod.WriterAgent(WriterServerConfig()).run("task", [finding], ["outline"], ["q"])

    assert fake_openai == []
