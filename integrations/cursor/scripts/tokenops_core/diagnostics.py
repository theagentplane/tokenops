"""``send-diagnostics``: help the maintainers find out why a policy cost more, without your logs.

The user starts a window (``start 7d``), works as usual, then runs ``review``: it sums up the window
from the local logs and shows everything that would be sent as a short table. Only ``send``, typed
after a review, sends it, and it sends exactly the reviewed text. Nothing runs in the background and
nothing is ever sent by itself.

``payload`` holds the schema and refuses anything outside it, ``form`` does the sending, and
``governor`` logs, as they happen, the follow-ups that can make a policy cost more.
"""

from __future__ import annotations

import json
import re
import statistics
import time
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path

from . import evaluate, form, governor, modes, payload, settings, surface
from .calls import new_call, rebuy_usd
from .cost import breakdown
from .doctor import Diagnosis
from .usage import Response

DOC = "https://github.com/theagentplane/tokenops/blob/main/TELEMETRY.md"
WINDOW = "diagnostics.json"
REVIEW = "diagnostics-review.json"
MANIFESTS = (
    *(".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "gemini-extension.json"),
    *("qwen-extension.json", "plugin.json", "package.json"),
)
NOT_SENT = (
    "prompts, replies, tool output, commands, file paths, project or",
    "session names, full model names, exact numbers or dates, your name,",
    "email or account",
)

Diagnose = Callable[[int, int], Diagnosis]
Usage = Callable[[str], "evaluate.Session | None"]
Tools = Callable[[], "dict[str, str]"]


def command(words: list[str], diagnose: Diagnose, session_usage: Usage, tools: Tools) -> str:
    action = words[0].lower() if words else "status"
    if action == "start":
        return _start(" ".join(words[1:]))
    if action == "stop":
        return _stop()
    if action == "review":
        return _review(diagnose, session_usage, tools)
    if action == "send":
        return _send()
    if action == "discard":
        _forget()
        return "Discarded. Nothing was sent."
    if action != "status":
        return f"Use: {_name()} start <days>d | stop | review | send | discard"
    return _status()


# ---- the window ------------------------------------------------------------ #


def _name() -> str:
    """The command as this agent spells it: ``/tokenops:send-diagnostics``."""
    return surface.current().saver.rsplit(" ", 1)[0].replace("saver", "send-diagnostics")


def _forget() -> None:
    for name in (WINDOW, REVIEW):
        (settings.data_dir() / name).unlink(missing_ok=True)


def _start(words: str) -> str:
    m = re.fullmatch(r"([0-9]{1,2}) ?(d|days?)?", words.strip().lower() or "7")
    days = int(m.group(1)) if m else 0
    if not 1 <= days <= 30:
        return f"Use: {_name()} start <days>d, from 1d to 30d"
    _forget()
    now = time.time()
    settings.write_json(WINDOW, {"start": now, "end": now + days * 86400})
    lines = [
        f"Diagnostics window started: {days} day{'' if days == 1 else 's'}. Work as usual.",
        "Nothing runs in the background and nothing is sent. When it ends, see what would be",
        f"sent with {_name()} review, and only then decide.",
    ]
    if not settings.load_config().get("saver"):
        on = surface.current().saver
        lines.append(f"Saver mode is off, so there is no policy to report on yet: {on}")
    return "\n".join(lines)


def _stop() -> str:
    window = settings.read_json(WINDOW)
    if not window:
        return f"No diagnostics window. Start one with {_name()} start 7d"
    window.update(end=min(window["end"], time.time()), told=True)
    settings.write_json(WINDOW, window)
    return f"Window ended. See what would be sent with {_name()} review"


def _status() -> str:
    window = settings.read_json(WINDOW)
    if not window:
        return (
            "Help the TokenOps maintainers see why a policy saved or cost you money. You see\n"
            "everything before it is sent, and only you can send it.\n"
            f"  Start:            {_name()} start 7d\n"
            f"  What can be sent: {DOC}"
        )
    left = window["end"] - time.time()
    when = f"is open for another {_span(left)}" if left > 0 else "has ended"
    return f"The diagnostics window {when}. Nothing was sent.\n  {_name()} review | stop | discard"


def _span(seconds: float) -> str:
    return f"{seconds / 86400:.0f} days" if seconds >= 2 * 86400 else f"{seconds / 3600:.0f} hours"


def ready_note() -> str:
    """Once, after the window ended: say that the review is ready. '' at any other time."""
    window = settings.read_json(WINDOW)
    if not window or window.get("told") or time.time() < window.get("end", 0):
        return ""
    settings.write_json(WINDOW, {**window, "told": True})
    return f"TokenOps: your diagnostics are ready. Nothing was sent. See them: {_name()} review"


# ---- review and send ------------------------------------------------------- #


def _review(diagnose: Diagnose, session_usage: Usage, tools: Tools) -> str:
    window = settings.read_json(WINDOW)
    if not window:
        return f"No diagnostics window. Start one with {_name()} start 7d"
    start, end = window["start"], min(window["end"], time.time())
    text = payload.encode(build(start, end, diagnose, session_usage, tools))
    path = settings.data_dir() / REVIEW
    path.write_text(text, encoding="utf-8")
    return "\n".join(table(json.loads(text), path))


def _send() -> str:
    if form.do_not_track():
        return "Not sent: DO_NOT_TRACK is set, so TokenOps will not send anything."
    try:
        text = (settings.data_dir() / REVIEW).read_text(encoding="utf-8")
    except OSError:
        return f"Nothing to send yet. Look at it first with {_name()} review"
    try:
        data = json.loads(text)
        payload.check(data)
        sid = data["submission_id"]
    except (ValueError, KeyError):
        return f"Not sent: the reviewed file was changed. Run {_name()} review again."
    target = form.config()
    if target is None:
        return f"Not sent: no form is configured. Saved locally: {_keep('outbox', sid, text)}"
    problem = form.post(target, text)
    if problem:
        return f"Not sent: {problem}. Your review is kept; you can try {_name()} send again."
    kept = _keep("sent", sid, text)
    _forget()
    return f"Sent. Thank you. Submission {sid}\nA copy of exactly what was sent: {kept}"


def _keep(folder: str, sid: str, text: str) -> Path:
    path = settings.data_dir() / f"diagnostics-{folder}" / f"{sid}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---- the payload ----------------------------------------------------------- #


def version() -> str:
    """This plugin's version, from its own manifest."""
    root = Path(__file__).resolve().parents[2]
    for name in MANIFESTS:
        try:
            found = str(json.loads((root / name).read_text(encoding="utf-8")).get("version"))
        except (OSError, ValueError, AttributeError):
            continue
        if payload.ALLOWED["plugin_version"].fullmatch(found):  # type: ignore[attr-defined]
            return found
    return "unknown"


def _breakdown(calls: Iterable) -> dict:
    return breakdown(Response(c.model, c.usage, c.usage.get("speed"), c.sub) for c in calls)


def build(start: float, end: float, diagnose: Diagnose, session_usage: Usage, tools: Tools) -> dict:
    back = int((time.time() - start) / 86400) + 1
    prompts = []
    for p in diagnose(back, 1).prompts:
        p.calls = [c for c in p.calls if start <= c.ts <= end]
        if p.calls:
            prompts.append(p)
    calls = [c for p in prompts for c in p.calls]
    cost = _breakdown(calls)
    spend = cost["cost_usd"]
    total = spend or 1e-9
    models: dict[str, float] = {}
    for model, m in cost["by_model"].items():
        name = payload.family(model)
        models[name] = models.get(name, 0.0) + m["cost_usd"] / total
    causes: dict[str, float] = {}
    for p in prompts:
        code = payload.TOP_CAUSES.get(p.cause)
        if code:
            causes[code] = causes.get(code, 0.0) + p.cost / total
    rows = [r for r in governor.recent(back) if start <= r["ts"] <= end]
    return {
        "schema_version": payload.SCHEMA,
        "submission_id": uuid.uuid4().hex,
        "agent": surface.current().slug,
        "plugin_version": version(),
        "window_days": min(30, max(1, round((end - start) / 86400))),
        "saver": "on" if settings.load_config().get("saver") else "off",
        "sessions": payload.count(len({p.session for p in prompts})),
        "prompts": payload.count(len(prompts)),
        "model_calls": payload.count(sum(c.n for c in calls)),
        "spend": payload.dollars(spend),
        "spend_by_kind": {k: payload.share(cost[f"cost_{k}"] / total) for k in payload.KINDS},
        "context_size": payload.tokens(statistics.median(c.ctx for c in calls) if calls else 0),
        "models": {k: payload.share(v) for k, v in _largest(models)},
        "top_causes": [{"cause": k, "share": payload.share(v)} for k, v in _largest(causes)[:3]],
        "policies": _policies(rows, total, _halves(session_usage, start, end), tools()),
    }


def _largest(shares: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(shares.items(), key=lambda kv: -kv[1])


def _halves(session_usage: Usage, start: float, end: float) -> dict:
    """The A/B halves, from the sessions whose last model call is inside the window."""
    return {
        name: {
            side: [s for s in group if s.calls and start <= s.calls[-1].ts <= end]
            for side, group in sides.items()
        }
        for name, sides in evaluate.halves(session_usage).items()
    }


def _policies(rows: list[dict], spend: float, halves: dict, tools: dict[str, str]) -> list[dict]:
    out = []
    for name in modes.SAVERS:
        if modes.why_not(name):
            continue
        sdk = modes.SDK.get(name, name)
        acted = [r for r in rows if sdk in r.get("acted", [])]
        # RTK and caveman do nothing where they are not installed or the agent runs its own.
        mode = "off" if tools.get(name, "on").startswith("off") else modes.mode(name)
        one: dict = {"policy": name, "mode": mode, "acted": payload.count(len(acted))}
        cuts = [(r, r["cut"][sdk]) for r in acted if (r.get("cut") or {}).get(sdk)]
        if cuts:
            usd = sum(r.get("usd", 0.0) * n / (r.get("removed") or n) for r, n in cuts)
            one["tokens_cut"] = payload.tokens(sum(n for _, n in cuts))
            one["saved"] = payload.dollars(usd)
            one["cut_sizes"] = _tally(payload.tokens(n) for _, n in cuts)
            one["tools"] = _tally(r.get("tool", "other") for r, _ in cuts)
        seen = []
        for code in payload.SEEN:
            found = [r for r in rows if r.get("cause") == code and r.get("policy") == name]
            if found:
                part = sum(r.get("usd", 0.0) for r in found) / spend
                times = payload.count(len(found))
                seen.append({"cause": code, "count": times, "cost_share": payload.share(part)})
        if seen:
            one["seen"] = seen
        sides = halves.get(name)
        if sides and (sides[True] or sides[False]):
            one["ab"] = _ab(sides[True], sides[False])
        out.append(one)
    return out


def _tally(names: Iterable[str]) -> dict[str, str]:
    counts: dict[str, int] = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    return {k: payload.count(v) for k, v in counts.items()}


def _per_prompt(sessions: list[evaluate.Session]) -> dict[str, float]:
    """One half's averages per prompt: cost by kind, model calls, and what expired caches cost."""
    sums: dict[str, float] = {}
    for s in sessions:
        calls = [new_call(c.ts, c.model, c.usage, c.gap, c.sub, c.n) for c in s.calls]
        cost = _breakdown(calls)
        one = {k: cost[f"cost_{k}"] for k in payload.KINDS}
        one["cost"] = cost["cost_usd"]
        one["calls"] = sum(c.n for c in calls)
        one["rebuy"] = sum(rebuy_usd(c) for c in calls if c.expired)
        for k, v in one.items():
            sums[k] = sums.get(k, 0.0) + v / s.prompts / len(sessions)
    return sums


def _ab(on: list[evaluate.Session], off: list[evaluate.Session]) -> dict:
    row = evaluate.row(on, off)
    out: dict = {
        "sessions_on": payload.count(row.on),
        "sessions_off": payload.count(row.off),
        "result": row.verdict,
    }
    if row.change is None:
        return out
    a, b = _per_prompt(on), _per_prompt(off)
    base = b["cost"] or 1e-9
    out["change"] = payload.change(row.change)
    out["change_by_kind"] = {k: payload.change((a[k] - b[k]) / base) for k in payload.KINDS}
    extra = a["cost"] - b["cost"]
    if extra > 0:
        longer = a["output"] / a["calls"] - b["output"] / b["calls"]
        why = {
            "extra_turns": max(0.0, a["calls"] - b["calls"]) * b["cost"] / b["calls"],
            "cache_break": max(0.0, a["rebuy"] - b["rebuy"]),
            "output_growth": max(0.0, longer) * a["calls"],
        }
        why["other"] = max(0.0, extra - sum(why.values()))
        whole = sum(why.values())
        out["extra_cost_from"] = [
            {"cause": k, "share": payload.share(v / whole)} for k, v in _largest(why) if v > 0
        ]
    return out


# ---- the table ------------------------------------------------------------- #


def _pairs(d: dict[str, str]) -> str:
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in d.items()) or "none"


def _causes(items: list[dict]) -> str:
    return ", ".join(f"{c['cause'].replace('_', ' ')} {c['share']}" for c in items) or "none"


def table(data: dict, path: Path) -> list[str]:
    """Everything in ``data``, for the user to judge before sending."""
    size = f"{data['sessions']} sessions, {data['prompts']} prompts, {data['model_calls']} calls"
    days = f"{data['window_days']} day{'' if data['window_days'] == 1 else 's'}"
    rows = [
        ("Agent", f"{data['agent']}, plugin {data['plugin_version']}, saver {data['saver']}"),
        ("Window", f"{days}: {size}"),
        ("Spend", f"{data['spend']} at list prices"),
        ("  by kind", _pairs(data["spend_by_kind"])),
        ("Models", _pairs(data["models"])),
        ("Context", f"{data['context_size']} tokens in a typical call"),
        ("Top causes", _causes(data["top_causes"])),
    ]
    lines = ["", "  Everything that would be sent, as ranges", ""]
    lines += [f"  {k:11s} {v}" for k, v in rows]
    lines += ["", "  Policy        Mode  Acted     Saved     Cost with it on (A/B)"]
    for p in data["policies"]:
        ab = p.get("ab")
        tested = f"{ab.get('change', 'too few sessions')} ({ab['result']})" if ab else "not tested"
        saved = p.get("saved", "-")
        lines.append(f"  {p['policy']:12s}  {p['mode']:4s}  {p['acted']:8s}  {saved:8s}  {tested}")
        lines += [f"                {more}" for more in _details(p)]
    lines += ["", f"  Random id   {data['submission_id']} (new for every review)"]
    lines += [f"  {'' if i else 'Not sent':11s} {text}" for i, text in enumerate(NOT_SENT)]
    lines += ["", f"  Exact text  {path}", f"  Every field {DOC}", ""]
    if form.do_not_track():
        lines.append("  DO_NOT_TRACK is set, so this cannot be sent.")
    else:
        where = "to the TokenOps maintainers' Google Form" if form.config() else "to a local file"
        lines.append(f"  Nothing was sent. To send exactly this {where}: {_name()} send")
    lines.append(f"  To delete it: {_name()} discard")
    return lines


def _details(p: dict) -> list[str]:
    more = []
    if "tokens_cut" in p:
        more.append(f"cut {p['tokens_cut']} tokens in all")
    if p.get("cut_sizes"):
        more.append(
            f"tokens per cut: {', '.join(f'{k} ({v}x)' for k, v in p['cut_sizes'].items())}"
        )
    if p.get("tools"):
        more.append(f"from tools: {', '.join(f'{k} ({v}x)' for k, v in p['tools'].items())}")
    for c in p.get("seen", []):
        what = c["cause"].replace("_", " ")
        more.append(f"{what}: {c['count']}x, {c['cost_share']} of spend")
    ab = p.get("ab")
    if ab:
        more.append(f"sessions: {ab['sessions_on']} on, {ab['sessions_off']} off")
        if "change_by_kind" in ab:
            more.append(f"change by kind: {_pairs(ab['change_by_kind'])}")
        if ab.get("extra_cost_from"):
            more.append(f"extra cost from: {_causes(ab['extra_cost_from'])}")
    return more
