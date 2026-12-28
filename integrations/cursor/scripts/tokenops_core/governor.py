"""The governor: TokenOps' savers and the SDK's policies, run from a coding agent's hooks.

Every agent's hooks turn their own payload into an ``Event`` and call ``handle(event, can)``,
where ``can`` is what that agent's hooks are able to do (``Can``). ``handle`` returns one
``Decision``, and the hook turns it back into the agent's own answer. A decision the agent cannot
carry is never made, so each agent gets every saving its hooks allow and nothing breaks where
they allow less (ADR 0017).

Savers, in the order they run:

* resume guard (``guard``): holds the first prompt after the prompt cache expired;
* spend cap: holds the next prompt once this session's or today's spend reaches the cap the
  user set, through the SDK's ``cost_budget`` policy;
* smart RTK (``rtk``): rewrites shell commands to their compact form;
* the SDK's tool policies (``tokenops_engine``, a generated copy of ``tokenops.framework``):
  ``tool_output_cap`` trims an oversized tool result, ``progress_guard`` steers, then stops, an
  agent repeating a call that returns the same thing, ``tool_output_prune`` (opt-in) hides
  comments and docstrings in code it reads.

Everything is off unless saver mode is on; then each saver follows its own setting (``modes``). Every
step fails open.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import guard, modes, payload, rtk, settings, surface

PROMPT, BEFORE_TOOL, AFTER_TOOL = "prompt", "before_tool", "after_tool"


class Can:
    """What an agent's hooks can do. ``handle`` only makes decisions in the agent's set."""

    BLOCK = "block"  # hold a prompt, with a message to the user
    CONTEXT = "context"  # add text to what the model reads next
    COMMAND = "command"  # rewrite a shell command before it runs
    OUTPUT = "output"  # replace a tool's output before the model reads it
    STOP = "stop"  # stop the agent's turn after a tool


DEFAULT_PARAMS: dict[str, dict] = {"tool_output_cap": {"cap_tokens": 8000}}
#: Policies that read the tool step window; replayed from the session's saved steps.
TOOL_POLICIES = {"tool_output_cap", "tool_output_prune", "progress_guard"}
KEEP_STEPS = 30
FOLLOW_STEPS = 5  # a call this soon after a trim or a rewrite may be its side effect
KEEP_TOKENS = 2000  # what a trimmed output keeps: head and tail
CHARS_PER_TOKEN = 4
MIN_TRIM = 2500  # the smallest cap ``saver trim`` takes: a trimmed output must come out smaller


@dataclass
class Event:
    kind: str  # PROMPT, BEFORE_TOOL or AFTER_TOOL
    session_id: str
    prompt: str = ""
    tool: str = ""
    tool_input: dict = field(default_factory=dict)
    tool_output: str = ""
    command: str = ""  # the shell command, when the tool is the agent's shell
    now: float | None = None  # the clock, for tests
    #: Whether the agent's shell is PowerShell: most agents' on Windows (Claude Code uses Git Bash).
    powershell: bool = os.name == "nt"
    #: The session's newest response, for the resume guard (``sessions.last_response``).
    last: Callable[[], dict | None] = lambda: None
    #: The session's model calls so far (``calls.Call``), for the spend cap.
    calls: Callable[[], list] = lambda: []


@dataclass
class Decision:
    block: str = ""  # hold the prompt (or stop after a tool) with this message
    context: str = ""  # add this to what the model reads
    command: str = ""  # run this shell command instead
    output: str | None = None  # the model reads this instead of the tool's output
    acted: list[str] = field(default_factory=list)  # which savers acted, for the log
    removed: int = 0  # tokens the savers took out of a tool result
    cut: dict[str, int] = field(default_factory=dict)  # the same, per policy

    def add_context(self, text: str) -> None:
        self.context = f"{self.context}\n{text}".strip()


def policies(session_id: str = "") -> dict[str, dict]:
    """The SDK tool policies to run in this session, with the user's parameters (``policies``)."""
    given = settings.load_config().get("policies")
    given = {k: v for k, v in given.items() if v} if isinstance(given, dict) else {}
    chosen = {}
    for saver, name in modes.SDK.items():
        if name in TOOL_POLICIES and modes.active(saver, session_id):
            params = given.get(name)
            chosen[name] = params if isinstance(params, dict) else DEFAULT_PARAMS.get(name, {})
    return chosen


def cap() -> dict | None:
    """The spend cap: ``{"usd": 5.0, "per": "day" | "session"}``, or None when it is off."""
    c = settings.load_config().get("cap")
    return c if isinstance(c, dict) and modes.mode("cap") == "on" else None


def handle(event: Event, can: set[str] | frozenset[str]) -> Decision:
    d = Decision()
    if not settings.load_config().get("saver"):
        return d
    try:
        if event.kind == PROMPT and Can.BLOCK in can:
            # A message no person typed is never held: nobody would send it again.
            held = modes.active("resume_guard", event.session_id) and not guard.automated(
                event.prompt
            )
            reason = guard.hold(event.last(), event.session_id, event.now) if held else None
            if reason:
                d.block, d.acted = reason, ["resume_guard"]
                _watch(event, "held", {})
                _log(event, d)
                return d
            if _watched(event, "held") is not None:
                _cause(event, "held_prompt_resent", "resume_guard")
            reason = _over_cap(event)
            if reason:
                d.block, d.acted = reason, ["cost_budget"]
        elif event.kind == BEFORE_TOOL and event.command and Can.COMMAND in can:
            new = rtk.for_session(event.session_id, event.command, event.powershell)
            before = _watched(event, "rewritten")
            if before and before["sig"] == _hash(event.command):
                _cause(event, "retry_after_rewrite", "rtk")
            if new:
                d.command, d.acted = new, ["rtk"]
                _watch(event, "rewritten", {"sig": _hash(event.command)})
        elif event.kind == AFTER_TOOL:
            if event.command:
                rtk.after(event.session_id, event.command, event.tool_output)
            _tool_policies(event, can, d)
    except Exception:  # noqa: BLE001 - a saver never breaks the agent
        if os.environ.get("TOKENOPS_DEBUG"):
            raise
    if d.acted:
        _log(event, d)
    return d


# ---- side effects, logged for ``diagnostics`` -------------------------------- #


def _watch(event: Event, what: str, data: dict) -> None:
    """Remember, as hashes only, what to look for in this session's next steps."""
    sid = event.session_id or "unknown"
    state = settings.load_session(sid)
    state[f"watch_{what}"] = {**data, "left": FOLLOW_STEPS}
    settings.save_session(sid, state)


def _watched(event: Event, what: str) -> dict | None:
    """What ``_watch`` left, if it is recent enough. A held prompt's is used once."""
    sid = event.session_id or "unknown"
    state = settings.load_session(sid)
    found = state.pop(f"watch_{what}", None)
    if not isinstance(found, dict):
        return None
    if what != "held" and found["left"] > 1:
        state[f"watch_{what}"] = {**found, "left": found["left"] - 1}
    settings.save_session(sid, state)
    return found


def _targets(tool_input: dict) -> list[str]:
    """Hashes of the files a tool call names, so a second look at one can be recognised."""
    text = json.dumps(tool_input, default=str)
    return sorted({_hash(w.lower()) for w in re.findall(r"[\w.-]*[\w-]\.\w{1,8}\b", text)})


def _cause(event: Event, cause: str, policy: str, usd: float = 0.0) -> None:
    _append({"session": event.session_id, "cause": cause, "policy": policy, "usd": round(usd, 6)})


# ---- the SDK engine -------------------------------------------------------- #


def _stack(chosen: dict[str, dict], prices: dict[int, int], budgets: list | None = None):
    """A Governor and its controls from the SDK's own config builder; None on Python < 3.10."""
    try:
        from tokenops_engine.config import build_governance_stack
    except Exception:  # noqa: BLE001 - the engine needs Python 3.10; savers above still run
        return None
    config = {"policies": chosen, "budgets": budgets or []}
    return build_governance_stack(config, lambda _p, _m, usage: prices.get(id(usage), 0))


def _attr(session_id: str, trace: str | None = None):
    from tokenops_engine.core import Attribution

    return Attribution(user="me", agent=surface.current().slug, trace_id=trace or session_id)


def _run(fn: Callable[[], object]) -> None:
    """Run one governor moment; HALT and REJECT land in the controls' event log, not here."""
    from tokenops_engine.core import Halt
    from tokenops_engine.engine import Throttled

    try:
        fn()
    except (Halt, Throttled):
        pass  # expected: how a control stops a run; the event log already has it


def _over_cap(event: Event) -> str | None:
    """Hold the prompt once when the spend cap is reached; sending again goes through."""
    c = cap()
    if not c:
        return None
    sid = event.session_id or "unknown"
    date = dt.date.today()
    today = date.isoformat()
    midnight = dt.datetime.combine(date, dt.time.min).timestamp()  # local time
    calls = event.calls()
    calls_today = [call for call in calls if call.ts >= midnight]
    state = settings.load_session(sid)
    # Other sessions add this to their daily total, so it is today's part under either cap.
    state.update(id=sid, spent=sum(call_cost(call) for call in calls_today), day=today)
    settings.save_session(sid, state)
    per_day = c.get("per") == "day"
    if per_day:  # a session can start before midnight
        calls = calls_today
    spent = sum(call_cost(call) for call in calls)
    others = 0.0
    if per_day:
        others = sum(
            s.get("spent", 0.0)
            for s in settings.all_sessions()
            if s.get("day") == today and s.get("id") != sid
        )
    limit = int(float(c["usd"]) * 1e6)
    budget = {"id": "cap", "limit_micros": limit, "dimension": "user" if per_day else "trace"}
    prices: dict[int, int] = {}
    stack = _stack({"cost_budget": {"budget": "cap"}}, prices, [budget])
    if stack is None:
        return None
    governor, controls = stack
    from tokenops_engine.core import Observation, Usage

    ledger = governor.ledger
    ledger.open_run(sid)
    if others:
        ledger.open_run("today")
        obs = Observation(
            attr=_attr(sid, "today"),
            node_type="delegate",
            boundary_id="other sessions today",
            ts=time.time(),
            rolled_up_cost_micros=int(others * 1e6),
        )
        _run(lambda: governor.observe(obs))
    for call in calls:
        u = call.usage
        usage = Usage(
            input=int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)),
            output=int(u.get("output_tokens", 0)),
            cached=int(u.get("cache_read_input_tokens", 0)),
        )
        prices[id(usage)] = int(call_cost(call) * 1e6)
        obs = Observation(
            attr=_attr(sid),
            node_type="llm",
            boundary_id="model",
            ts=call.ts,
            model=call.model,
            usage=usage,
        )
        _run(lambda o=obs: governor.observe(o))
        if ledger.is_halted(sid):
            break
    if not ledger.is_halted(sid) and not (per_day and others * 1e6 >= limit):
        return None
    total = spent + others
    key = today if per_day else "session"
    warned = state.get("cap_warned") or []
    if len(warned) == 2 and warned[0] == key and total < warned[1] * 1.25:
        return None  # warned already: warn again only after another quarter of the cap
    state["cap_warned"] = [key, round(total, 4)]
    settings.save_session(sid, state)
    scope = "today" if per_day else "in this session"
    s = surface.current()
    return (
        f"TokenOps: you have spent ${total:.2f} {scope}, at API list prices; your cap is "
        f"${float(c['usd']):.2f}.\n"
        "  - Send the same message again to continue anyway.\n"
        f"  - Or change the cap: {s.saver.rsplit(' ', 1)[0]} cap <dollars> [day|session], "
        "or 'cap off'."
    )


def _tool_policies(event: Event, can: set[str] | frozenset[str], d: Decision) -> None:
    chosen = policies(event.session_id)
    if not chosen or not event.tool or not can & {Can.CONTEXT, Can.OUTPUT, Can.STOP}:
        return  # nothing this agent could do with what the policies decide
    stack = _stack(chosen, {})
    if stack is None:
        return
    governor, controls = stack
    from tokenops_engine.core import ActionKind

    sid = event.session_id or "unknown"
    state = settings.load_session(sid)
    steps = state.get("tool_steps") or []
    governor.ledger.open_run(sid)
    for s in steps:  # replay the window so progress_guard sees what came before
        _run(lambda s=s: governor.observe(_tool_obs(sid, s)))
    seen = len(getattr(controls, "event_log", []))
    text = event.tool_output or ""
    if Can.OUTPUT in can and "tool_output_prune" in chosen:
        shaped = governor.shape_tool_result(event.tool, text)
        if shaped is not None:
            d.cut["tool_output_prune"] = _tokens(text, shaped)
            d.output, text = shaped, shaped
            d.acted.append("tool_output_prune")
    step = {
        "tool": event.tool,
        "sig": _hash(event.tool + json.dumps(event.tool_input, sort_keys=True, default=str)),
        "hash": _hash(text),
        "chars": len(text),
        "ts": time.time(),
    }
    _run(lambda: governor.observe(_tool_obs(sid, step)))
    halted = False
    for action in controls.event_log[seen:]:
        if action.kind is ActionKind.HALT:
            halted = True
            if Can.STOP in can:
                d.block = f"TokenOps stopped this turn: {action.reason}"
            elif Can.CONTEXT in can:
                d.add_context(f"TokenOps: {action.reason}. Stop and ask the user how to go on.")
            else:
                continue
        elif action.kind is ActionKind.INJECT and action.replace_tool_result:
            if Can.OUTPUT in can:
                d.output = trim(text, action.reason)
                d.cut["tool_output_cap"] = _tokens(text, d.output)
            elif Can.CONTEXT in can:
                d.add_context(
                    "TokenOps: that output was very large. Next time read only the part you "
                    "need (head, tail, grep, a line range)."
                )
            else:
                continue
        elif action.inject_message and Can.CONTEXT in can:
            d.add_context(f"TokenOps: {action.inject_message}")
        else:
            continue
        d.acted.append(action.policy_id or action.kind.value)
    if d.output is not None:
        d.removed = _tokens(event.tool_output or "", d.output)
    state["tool_steps"] = [] if halted else [*steps, step][-KEEP_STEPS:]
    settings.save_session(sid, state)
    targets = _targets(event.tool_input)
    trimmed = _watched(event, "trimmed")
    if trimmed and set(trimmed["targets"]) & set(targets):
        read = len(text if d.output is None else d.output) // CHARS_PER_TOKEN
        _cause(event, "reread_after_trim", "trim", _input_usd(_model(event), read))
    if "tool_output_cap" in d.cut and targets:
        _watch(event, "trimmed", {"targets": targets})


def _tool_obs(session_id: str, step: dict):
    from tokenops_engine.core import Observation

    return Observation(
        attr=_attr(session_id),
        node_type="tool",
        boundary_id=step["tool"],
        ts=step["ts"],
        output={"size_chars": step["chars"]},
        signature=step["sig"],
        result_hash=step["hash"],
    )


def _tokens(before: str, after: str) -> int:
    """Tokens a shorter output leaves out, about."""
    return max(0, len(before) - len(after)) // CHARS_PER_TOKEN


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def trim(text: str, why: str = "") -> str:
    """Keep the head and tail of an oversized output, and say how to read the rest."""
    keep = KEEP_TOKENS * CHARS_PER_TOKEN
    head, tail = text[: keep * 2 // 3], text[-(keep // 3) :]
    lines = text.count("\n") + 1
    return (
        f"{head}\n\n[TokenOps trimmed this output: {len(text):,} characters, {lines:,} lines"
        f"{' (' + why + ')' if why else ''}. Kept the start and the end. Read the part you need "
        "with a narrower command: head, tail, grep, or a line range.]\n\n"
        f"{tail}"
    )


def _log(event: Event, d: Decision) -> None:
    """One line per action in the data folder, for ``saver status``."""
    row: dict = {"session": event.session_id, "event": event.kind}
    if d.removed:
        usd = round(_input_usd(_model(event), d.removed), 6)
        row.update(removed=d.removed, usd=usd, cut=d.cut, tool=payload.tool_category(event.tool))
    _append({**row, "acted": d.acted})


def _append(row: dict) -> None:
    try:
        with open(settings.data_dir() / "actions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), **row}) + "\n")
    except OSError:
        pass  # fail open: a log that cannot be written must not break the session


def _model(event: Event) -> str:
    return (event.last() or {}).get("model") or surface.current().default_model


def _input_usd(model: str, tokens: int) -> float:
    from .prices import price_for

    return tokens * price_for(model)[0]["input"] / 1e6


def recent(days: int) -> list[dict]:
    """The action log's rows from the last ``days`` days."""
    rows = []
    cutoff = time.time() - days * 86400
    try:
        with open(settings.data_dir() / "actions.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("ts", 0) >= cutoff:
                    rows.append(row)
    except OSError:
        pass  # no log yet, or it cannot be read: report no actions
    return rows


def recent_actions(days: int = 7) -> dict[str, int]:
    """How often each saver acted in the last ``days`` days."""
    counts: dict[str, int] = {}
    for row in recent(days):
        for name in row.get("acted", []):
            counts[name] = counts.get(name, 0) + 1
    return counts


def cut_by_policy(days: int = 7) -> dict[str, tuple[int, float]]:
    """Tokens each policy cut from tool results, and their price at one read."""
    total: dict[str, tuple[int, float]] = {}
    for row in recent(days):
        if not row.get("removed"):
            continue
        for name, tokens in (row.get("cut") or {"tool_output_cap": row["removed"]}).items():
            had = total.get(name, (0, 0.0))
            usd = row.get("usd", 0.0) * tokens / row["removed"]
            total[name] = (had[0] + tokens, had[1] + usd)
    return total


def saved(days: int = 7) -> dict:
    """What saver mode measurably kept out of the context: {"usd", "tokens", "outputs"}.

    Only tokens taken out of tool results count, once each at the input price. Later calls would
    have re-read them too, and RTK and the resume guard save as well, but those are not measured
    per action, so this is a floor.
    """
    rows = [r for r in recent(days) if r.get("removed")]
    return {
        "usd": sum(r.get("usd", 0.0) for r in rows),
        "tokens": sum(r["removed"] for r in rows),
        "outputs": len(rows),
    }


def status_lines() -> list[str]:
    """Saver-mode status lines every plugin shares: the cap's amount, what was cut, what acted."""
    c = cap()
    lines = []
    if c:
        lines.append(f"  Spend cap:    ${float(c['usd']):.2f} per {c.get('per', 'session')}")
    kept_out = saved()
    if kept_out["tokens"]:
        lines.append(
            f"  Saved (7 d):  about ${kept_out['usd']:.2f}, {kept_out['tokens']:,} tokens trimmed "
            f"from {kept_out['outputs']} tool results"
        )
    acted = recent_actions()
    if acted:
        names = [f"{modes.NAME_OF.get(k, k)} {v}x" for k, v in sorted(acted.items())]
        lines.append("  Acted (7 d):  " + ", ".join(names))
    return lines


def call_cost(call) -> float:
    """A model call's cost in USD, priced here when the reader has not priced it yet."""
    if call.cost:
        return call.cost
    from .prices import usage_cost

    return usage_cost(call.model, call.usage)[0]


def session_calls(events: list) -> list:
    """The model calls in one session's events (``sessions.Typed`` / ``sessions.Used``)."""
    from .sessions import prompts

    return [c for p in prompts(events, "", "", set()) for c in p.calls]
