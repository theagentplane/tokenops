"""Aggregate Codex model usage and experiment results without retaining conversations."""

from __future__ import annotations

import datetime as dt
import json
import random
import re
from collections import defaultdict
from typing import Any

from . import rtk, store

TEST_EXIT_FAILURE = re.compile(r"\b(?:exit(?:ed)?\s+code|code)\s*[:=]?\s*[1-9]\d*\b", re.I)
TEST_PASS = re.compile(r"\b\d+\s+passed\b|\ball\s+tests\s+passed\b", re.I)


def start_session(payload: dict) -> None:
    """Initialize a session once; experiment assignment persists across resume/compaction."""
    session_id = str(payload.get("session_id") or "unknown")
    state = store.session(session_id)
    if "rtk_arm" not in state:
        mode = store.config().get("mode", "off")
        state["experiment_mode"] = mode == "experiment"
        state["rtk_arm"] = mode == "on" or (mode == "experiment" and random.random() < 0.5)
    state.setdefault("started_at", _now())
    state["last_seen"] = _now()
    state.setdefault("model_usage", {})
    state.setdefault("prompts", 0)
    state.setdefault("requests", 0)
    state.setdefault("rtk_rewrites", 0)
    state.setdefault("test_runs", 0)
    state.setdefault("test_passes", 0)
    state.setdefault("test_failures", 0)
    state.setdefault("test_unknown", 0)
    store.save_session(session_id, state)


def prompt(payload: dict) -> None:
    """Count prompts without storing their text."""
    session_id = str(payload.get("session_id") or "unknown")
    state = store.session(session_id)
    state["prompts"] = int(state.get("prompts", 0)) + 1
    state["last_seen"] = _now()
    store.save_session(session_id, state)


def model_request(payload: dict) -> None:
    """Aggregate numeric token usage for one model request attempt."""
    usage = payload.get("token_usage")
    if not isinstance(usage, dict):
        return
    numeric = {
        str(key): int(value)
        for key, value in usage.items()
        if "token" in str(key).lower()
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value >= 0
    }
    if not numeric:
        return
    session_id = str(payload.get("session_id") or "unknown")
    state = store.session(session_id)
    state.setdefault("model_usage", {})
    model = str(payload.get("model") or "unknown")
    totals = state["model_usage"].setdefault(model, {})
    for key, value in numeric.items():
        totals[key] = int(totals.get(key, 0)) + value
    state["requests"] = int(state.get("requests", 0)) + 1
    state["failed_requests"] = int(state.get("failed_requests", 0)) + (
        payload.get("status") != "completed"
    )
    state["last_seen"] = _now()
    store.save_session(session_id, state)


def tool_result(payload: dict) -> None:
    """Record a coarse test outcome when a Bash command is clearly a test run."""
    command = str((payload.get("tool_input") or {}).get("command") or "")
    if not rtk.TEST.search(command):
        return
    session_id = str(payload.get("session_id") or "unknown")
    state = store.session(session_id)
    response = payload.get("tool_response")
    text = response if isinstance(response, str) else json.dumps(response, sort_keys=True)
    if rtk.FAILED.search(text) or TEST_EXIT_FAILURE.search(text):
        outcome = "failure"
    elif TEST_PASS.search(text):
        outcome = "pass"
    else:
        outcome = "unknown"
    state["test_runs"] = int(state.get("test_runs", 0)) + 1
    key = {"failure": "test_failures", "pass": "test_passes", "unknown": "test_unknown"}[outcome]
    state[key] = int(state.get(key, 0)) + 1
    if outcome != "unknown":
        state["last_test_failed"] = outcome == "failure"
    store.save_session(session_id, state)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _tokens(session: dict[str, Any]) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for model in session.get("model_usage", {}).values():
        for name, count in model.items():
            totals[name] += int(count)
    return dict(totals)


def _total_tokens(tokens: dict[str, int]) -> int:
    """Count input and output once; cached and reasoning counts can be subsets."""
    if "input_tokens" in tokens or "output_tokens" in tokens:
        return tokens.get("input_tokens", 0) + tokens.get("output_tokens", 0)
    return sum(
        count
        for name, count in tokens.items()
        if "cached" not in name.lower() and "reasoning" not in name.lower()
    )


def report(days: int = 30) -> dict[str, Any]:
    """Summarize local usage and, when available, experiment arms."""
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    sessions = []
    for row in store.all_sessions():
        try:
            seen = dt.datetime.fromisoformat(row.get("last_seen", "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if seen >= cutoff:
            sessions.append(row)
    totals: dict[str, int] = defaultdict(int)
    arms: dict[str, dict[str, list[float]]] = {
        "rtk_on": {"usage_per_prompt": [], "test_pass_rate": []},
        "rtk_off": {"usage_per_prompt": [], "test_pass_rate": []},
    }
    for row in sessions:
        usage = _tokens(row)
        for name, count in usage.items():
            totals[name] += count
        prompt_count = int(row.get("prompts", 0))
        if row.get("experiment_mode"):
            arm = "rtk_on" if row.get("rtk_arm") else "rtk_off"
            total_tokens = _total_tokens(usage)
            if prompt_count:
                arms[arm]["usage_per_prompt"].append(total_tokens / prompt_count)
            tests = int(row.get("test_passes", 0)) + int(row.get("test_failures", 0))
            if tests:
                arms[arm]["test_pass_rate"].append(int(row.get("test_passes", 0)) / tests)
    return {
        "days": days,
        "sessions": len(sessions),
        "prompts": sum(int(row.get("prompts", 0)) for row in sessions),
        "requests": sum(int(row.get("requests", 0)) for row in sessions),
        "failed_requests": sum(int(row.get("failed_requests", 0)) for row in sessions),
        "rtk_rewrites": sum(int(row.get("rtk_rewrites", 0)) for row in sessions),
        "test_runs": sum(int(row.get("test_runs", 0)) for row in sessions),
        "test_unknown": sum(int(row.get("test_unknown", 0)) for row in sessions),
        "tokens": dict(totals),
        "total_tokens": sum(_total_tokens(_tokens(row)) for row in sessions),
        "experiment": {
            arm: {
                "sessions": sum(
                    bool(row.get("experiment_mode"))
                    and bool(row.get("rtk_arm")) == (arm == "rtk_on")
                    for row in sessions
                ),
                "mean_tokens_per_prompt": _mean(values["usage_per_prompt"]),
                "test_pass_rate": _mean(values["test_pass_rate"]),
            }
            for arm, values in arms.items()
        },
        "quality_note": "Test pass rate uses only outcomes recognizable in tool output; unknown outcomes are excluded. It is not a task-success guarantee.",
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None
