"""Spend caps: several at once, by segment and time frame, that stop a run (ADR 0031)."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sqlite3
import sys

import pytest

INTEGRATIONS = pathlib.Path(__file__).resolve().parents[2] / "integrations"
#: Plugin, its package and whether its hooks can refuse a tool call.
PLUGINS = {
    "claude-code": "tokenops_cc",
    "codex": "tokenops_codex",
    "gemini-cli": "tokenops_gemini",
    "qwen-code": "tokenops_qwen",
    "antigravity": "tokenops_agy",
    "copilot-cli": "tokenops_copilot",
    "opencode": "tokenops_opencode",
    "pi": "tokenops_pi",
    "cursor": "tokenops_cursor",
}
#: Wednesday 16 December 2026, 15:00 local time.
NOW = dt.datetime(2026, 12, 16, 15).timestamp()
HOUR, DAY = 3600, 86400


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith("tokenops_"):
            del sys.modules[name]


@pytest.fixture
def load(tmp_path, monkeypatch):
    _purge()
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    for name in ("TOKENOPS_SESSION", "TOKENOPS_PROJECT", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "")

    def _load(plugin: str):
        monkeypatch.syspath_prepend(str(INTEGRATIONS / plugin / "scripts"))
        __import__(PLUGINS[plugin])
        from tokenops_core import caps

        return caps

    yield _load
    _purge()


@pytest.fixture
def caps(load):
    return load("claude-code")


def _set(caps, *commands, now=NOW, prompts=lambda _days: []):
    from tokenops_core import settings

    config = {**settings.load_config(), "saver": True}
    for command in commands:
        assert caps.change(command.split(), config, prompts, now) == ""
    settings.save_config(config)
    return caps.load()


def _rows(*spent, model="claude-opus-5-5"):
    """(hours before NOW, USD) pairs."""
    return [(NOW - h * HOUR, model, usd) for h, usd in spent]


def _spent(caps, rows, session="s1", project="shop", now=NOW):
    return [round(t.spent, 2) for t in caps.totals(caps.load(), rows, session, project, "", now)]


def _event(kind, usd, session="s1", **fields):
    from tokenops_core import governor
    from tokenops_core.calls import Call

    calls = [Call(NOW - 60, usd, "claude-opus-5-5", {}, None)] if usd else []
    return governor.handle(
        governor.Event(kind, session, calls=lambda: calls, now=NOW, **fields),
        frozenset({"block", "refuse", "command"}),
    )


# ---- the command ------------------------------------------------------------- #


@pytest.mark.parametrize(
    "command, wanted",
    [
        ("5", {"usd": 5.0, "per": "session"}),
        ("$5 day", {"usd": 5.0, "per": "day"}),
        ("20 week project", {"usd": 20.0, "per": "week", "project": "shop"}),
        ("5 day model Opus", {"usd": 5.0, "per": "day", "model": "opus"}),
        ("10 8h", {"usd": 10.0, "per": "hours", "hours": 8.0, "from": NOW}),
        ("10 session now", {"usd": 10.0, "per": "session", "from": NOW, "session": "s1"}),
        ("+3", {"usd": 3.0, "per": "session", "from": NOW, "session": "s1"}),
    ],
)
def test_a_cap_is_read_as_typed(caps, monkeypatch, command, wanted):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "C:\\work\\shop")
    assert _set(caps, command) == [wanted]


@pytest.mark.parametrize("command", ["x", "0", "-5", "nan", "inf", "5 month", "5 model", "0h", "+"])
def test_a_wrong_cap_changes_nothing(caps, command):
    config = {"cap": {"usd": 1, "per": "day"}}
    assert "cap" in caps.change(command.split(), config, now=NOW)
    assert config == {"cap": {"usd": 1, "per": "day"}}


def test_caps_add_up_replace_their_own_kind_and_go_one_by_one(caps):
    assert [c["usd"] for c in _set(caps, "5 day", "20 week", "6 day")] == [20, 6]
    assert [c["usd"] for c in _set(caps, "off 1")] == [6]
    assert "number" in caps.change(["off", "7"], {"caps": caps.load()}, now=NOW)
    assert _set(caps, "off") == []


def test_the_cap_of_an_earlier_version_still_works_and_is_moved(caps):
    config = {"cap": {"usd": 1.0, "per": "day"}}
    assert caps.load(config) == [{"usd": 1.0, "per": "day"}]
    caps.change(["9", "week"], config, now=NOW)
    assert "cap" not in config and [c["usd"] for c in config["caps"]] == [1.0, 9.0]


def test_a_cap_edited_by_hand_into_nonsense_is_left_out(caps):
    bad = [{"usd": "x"}, {"usd": 5, "per": "year"}, 7, {"usd": 2, "per": "day"}]
    assert caps.load({"caps": bad}) == [{"usd": 2, "per": "day"}]
    assert caps.load({"caps": None}) == [] and caps.load({}) == []


# ---- what counts --------------------------------------------------------------- #


def test_each_time_frame_counts_its_own_spend(caps):
    _set(caps, "99 session", "99 day", "99 week", "99 8h")
    rows = _rows((24 * 5, 1), (24, 2), (2, 4), (0, 8))  # Friday, yesterday, today, now
    assert _spent(caps, rows) == [15, 12, 14, 8]


def test_a_week_starts_on_monday_and_a_day_at_midnight(caps):
    monday = dt.datetime(2026, 12, 14).timestamp()
    assert caps.window({"usd": 1, "per": "week"}, NOW) == (monday, monday + 7 * DAY)
    assert caps.window({"usd": 1, "per": "day"}, NOW)[0] == monday + 2 * DAY


def test_an_hours_cap_ends_by_itself(caps):
    _set(caps, "1 8h")
    spent = [(NOW + HOUR, "m", 5.0)]
    assert caps.check(caps.load(), spent, now=NOW + 2 * HOUR)
    assert not caps.check(caps.load(), spent, now=NOW + 8 * HOUR)
    assert "(ended)" in caps.status_lines(now=NOW + 9 * HOUR)[0]
    assert len(_set(caps, "5 day", now=NOW + 9 * HOUR)) == 1  # and is dropped


def test_segments_count_only_their_project_and_model(caps, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/shop")
    _set(caps, "99 day project", "99 day model opus")
    later = NOW + 2 * HOUR
    caps.record("other", "blog", _rows((-1, 1)), later)
    caps.record("third", "shop", _rows((-1, 2), model="claude-sonnet-5-5"), later)
    mine = _rows((1, 4))
    assert _spent(caps, mine, now=later) == [6, 5]
    assert _spent(caps, mine, project="blog", now=later) == [5]  # the project cap does not cover it


def test_spend_before_the_cap_was_set_counts_once(caps):
    from tokenops_core.calls import Call, Prompt

    def prompts(days):
        assert days == 7
        call = lambda h, usd: Call(NOW - h * HOUR, usd, "claude-opus-5-5", {}, None)  # noqa: E731
        old = Prompt(NOW, "", "shop", "/logs/old.jsonl", [call(3, 1)])
        mine = Prompt(NOW, "", "shop", "/logs/s1.jsonl", [call(2, 2)])
        return [old, mine]

    _set(caps, "99 week", prompts=prompts)
    assert _spent(caps, _rows((2, 2))) == [3]  # this session's own log is read live
    # The old session goes on: its file repeats what _before.json has, and adds $4.
    caps.record("old", "shop", [*_rows((3, 1)), (NOW + 60, "claude-opus-5-5", 4.0)], NOW + 60)
    assert _spent(caps, _rows((2, 2)), now=NOW + 120) == [7]


def test_logs_that_cannot_be_read_do_not_stop_a_cap_from_being_set(caps):
    def boom(_days):
        raise ValueError("bad log")

    assert len(_set(caps, "5 week", prompts=boom)) == 1


# ---- stopping and going on ------------------------------------------------------ #


def test_a_reached_cap_refuses_every_tool_and_holds_every_message(caps):
    _set(caps, "1")
    for usd, stopped in ((0.5, False), (1.0, True), (1.0, True)):
        tool = _event("before_tool", usd, tool="Read")
        assert bool(tool.refuse) is stopped
        assert bool(_event("prompt", usd, prompt="go on").block) is stopped
    assert "short summary" in tool.refuse and "cap +1" in tool.refuse and "$1.00" in tool.refuse


def test_the_message_names_the_cap_that_was_reached(caps):
    _set(caps, "50 week", "1 day model opus")
    held = _event("prompt", 2.0, prompt="go on").block
    assert "today on models named 'opus'" in held and "week" not in held


def test_going_on_gives_that_much_more_and_then_stops_again(caps, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    _set(caps, "1 day", "2")
    rows = _rows((1, 3))
    assert len(caps.check(caps.load(), rows, "s1", now=NOW)) == 2
    _set(caps, "+5")
    assert not caps.check(caps.load(), rows, "s1", now=NOW)
    assert not caps.check(caps.load(), [*rows, (NOW + 1, "m", 4.9)], "s1", now=NOW + 2)
    reached = caps.check(caps.load(), [*rows, (NOW + 1, "m", 5.0)], "s1", now=NOW + 2)
    assert [round(r.limit) for r in reached] == [8, 8, 5]
    # Another session keeps the plain $2 cap, and tomorrow the daily cap is $1 again.
    assert [c.cap["usd"] for c in caps.check(caps.load(), _rows((99, 3)), "s2", now=NOW)] == [2]
    tomorrow = [(NOW + DAY, "m", 1.5)]
    assert [c.limit < 2 for c in caps.check(caps.load(), tomorrow, "s3", now=NOW + DAY)] == [True]


def test_a_model_cap_lets_you_switch_models(caps):
    _set(caps, "1 day model opus")
    assert _event("prompt", 2.0, prompt="go on").block  # the log cannot show a switch ...
    assert not _event("prompt", 2.0, prompt="go on").block  # ... so sending it again tries
    assert _event("before_tool", 2.0, tool="Read").refuse  # still on Opus
    assert not _event("before_tool", 2.0, tool="Read", model="claude-sonnet-5-5").refuse
    assert not _event("prompt", 2.0, prompt="new", model="claude-sonnet-5-5").block


def test_only_a_command_the_user_typed_runs_at_the_cap(caps):
    _set(caps, "1")
    lift = {"tool": "Bash", "command": "tokenops saver cap off"}
    assert _event("before_tool", 2.0, **lift).refuse  # the agent on its own
    assert not _event("prompt", 2.0, prompt="$tokenops:saver cap +5").block
    assert not _event("before_tool", 2.0, **lift).refuse
    assert _event("prompt", 2.0, prompt="go on").block  # the next message ends it
    assert _event("before_tool", 2.0, **lift).refuse
    assert not _event("prompt", 2.0, prompt="/tokenops-saver cap +5").block
    tries = [bool(_event("before_tool", 2.0, **lift).refuse) for _ in range(caps.COMMAND_CALLS + 1)]
    assert tries == [False] * caps.COMMAND_CALLS + [True]


def test_nothing_is_read_or_refused_without_a_cap_or_with_saver_mode_off(caps):
    from tokenops_core import governor, settings

    def boom():
        raise AssertionError("the log was read")

    event = governor.Event("before_tool", "s1", tool="Read", calls=boom)
    settings.save_config({"saver": True})
    assert not governor.handle(event, {"refuse"}).refuse
    settings.save_config({"saver": False, "caps": [{"usd": 1}]})
    assert not governor.handle(event, {"refuse"}).refuse


def test_status_shows_each_cap_and_what_was_spent(caps):
    _set(caps, "5 day", "9 week model opus")
    caps.record("s1", "shop", _rows((-1, 2.5)), NOW + 2 * HOUR)
    assert caps.status_lines(now=NOW + 2 * HOUR) == [
        "  Spend cap 1:  $5.00 per day: $2.50 spent",
        "  Spend cap 2:  $9.00 per week, models named 'opus': $2.50 spent",
    ]


def test_keep_warm_does_not_ping_past_a_cap(caps, monkeypatch):
    from tokenops_cc import guard, keepwarm

    _set(caps, "1")
    monkeypatch.setattr(guard, "calls", lambda _path: _calls_worth(2.0))
    monkeypatch.setattr(keepwarm, "enabled", lambda _sid: True)
    monkeypatch.setattr(keepwarm, "online", lambda: True)
    last = {"ts": NOW, "model": "claude-opus-5-5", "context": 90_000}
    monkeypatch.setattr(keepwarm, "last_call", lambda _path: last)
    clock = lambda: NOW + 60  # noqa: E731
    assert keepwarm._send("s1", {}, "x.jsonl", NOW, clock, lambda _s: None) is None
    assert keepwarm.load("s1")["why"] == "a spend cap is reached"


# ---- each agent ------------------------------------------------------------------ #


def _calls_worth(usd):
    from tokenops_core.calls import Call

    return [Call(NOW - 60, usd, "m", {}, None)]


def _denied(plugin, out):
    """The reason in the agent's own shape of a refusal."""
    if plugin in ("claude-code", "codex", "qwen-code"):
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        return out["hookSpecificOutput"]["permissionDecisionReason"]
    if plugin in ("gemini-cli", "antigravity"):
        assert out["decision"] == "deny"
        return out["reason"]
    if plugin == "copilot-cli":
        assert out["permissionDecision"] == "deny"
        return out["permissionDecisionReason"]
    return out["refuse"]


BEFORE_TOOL = {"gemini-cli": "BeforeTool", "copilot-cli": "preToolUse", "cursor": "preToolUse"}
BEFORE_TOOL.update({"opencode": "BeforeTool", "pi": "BeforeTool"})


@pytest.mark.parametrize("plugin", sorted(PLUGINS))
def test_every_agent_refuses_a_tool_that_is_not_the_shell(load, monkeypatch, plugin):
    caps = load(plugin)
    from tokenops_core import governor

    if plugin == "claude-code":
        from tokenops_cc import guard, rtk

        monkeypatch.setattr(guard, "calls", lambda _path: _calls_worth(2.0))
        handler = rtk.pre_tool_use
    else:
        hooks = __import__(f"{PLUGINS[plugin]}.hooks", fromlist=["HANDLERS"])
        monkeypatch.setattr(governor, "session_calls", lambda *_logs: _calls_worth(2.0))
        handler = hooks.HANDLERS[BEFORE_TOOL.get(plugin, "PreToolUse")]
    ids = dict.fromkeys(("session_id", "sessionId", "conversationId", "session_file"), "s1")
    payload = {**ids, "tool_name": "Read", "tool_input": {"path": "a"}, "cwd": "/work/shop"}
    payload.update(toolName="view", toolArgs={"path": "a"}, toolCall={"name": "view_file"})
    _set(caps, "5")
    assert not handler(payload)
    _set(caps, "1")
    if plugin == "cursor":  # its hooks report tokens only when a turn ends
        assert not handler(payload)
    else:
        assert "spend cap reached" in _denied(plugin, handler(payload))


def test_the_tool_hooks_cover_every_tool():
    """A cap that only the shell obeyed would let a run read, edit and search on."""
    files = {
        "claude-code/hooks/hooks.json": "PreToolUse",
        "codex/hooks/hooks.json": "PreToolUse",
        "gemini-cli/hooks/hooks.json": "BeforeTool",
        "qwen-code/hooks/hooks.json": "PreToolUse",
        "copilot-cli/com.github.copilot/hooks/hooks.json": "preToolUse",
    }
    for name, event in files.items():
        hooks = json.loads((INTEGRATIONS / name).read_text(encoding="utf-8"))["hooks"]
        assert all("matcher" not in entry for entry in hooks[event]), name


# ---- subagents that write logs of their own ---------------------------------------- #


def _rollout(folder, name, sid, parent=None):
    meta = {"id": sid, "cwd": "/work/shop", **({"parent_thread_id": parent} if parent else {})}
    use = {"response_id": f"r-{sid}", "model": "gpt-6-sol", "usage": {"output_tokens": 10}}
    stamp = "2026-12-16T09:00:00Z"
    rows = [
        {"type": "session_meta", "timestamp": stamp, "payload": meta},
        {"type": "token_usage_record", "timestamp": stamp, "payload": use},
    ]
    path = folder / f"rollout-{name}-{sid}.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    return str(path)


def test_codex_subagents_count_from_either_side(load, tmp_path, monkeypatch):
    load("codex")
    from tokenops_codex import rollout
    from tokenops_core import governor

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    folder = tmp_path / "codex" / "sessions" / "2026" / "12" / "16"
    folder.mkdir(parents=True)
    main = _rollout(folder, "2026-12-16T09-00-00", "aaa")
    child = _rollout(folder, "2026-12-16T09-01-00", "bbb", "aaa")
    grandchild = _rollout(folder, "2026-12-16T09-02-00", "ccc", "bbb")
    _rollout(folder, "2026-12-16T09-03-00", "ddd")  # another session
    for path in (main, child, grandchild):
        assert rollout.root(path) == "aaa"
        assert len(governor.session_calls(*rollout.family_events(path))) == 3
    assert rollout.family_events("") == [] and rollout.root("") == ""


def test_opencode_subagents_count_from_either_side(load, tmp_path, monkeypatch):
    load("opencode")
    from tokenops_core import governor
    from tokenops_opencode import store

    db = tmp_path / "opencode.db"
    monkeypatch.setenv("OPENCODE_DB", str(db))
    con = sqlite3.connect(db)
    con.executescript(
        "create table session (id text, parent_id text);"
        "create table message (id text, session_id text, time_created integer, data text);"
        "create table part (id text, message_id text, session_id text, time_created integer,"
        " data text);"
        "insert into session values ('a', null), ('b', 'a'), ('c', 'b'), ('d', null);"
    )
    reply = {"role": "assistant", "modelID": "m", "tokens": {"input": 5, "output": 5}}
    for sid in "abcd":
        con.execute("insert into message values (?, ?, 1, ?)", (f"m{sid}", sid, json.dumps(reply)))
    con.commit()
    con.close()
    for sid in "abc":
        assert store.root(sid) == "a"
        assert len(governor.session_calls(*store.family_events(sid))) == 3


@pytest.mark.parametrize(
    "plugin, reader, log, sub",
    [
        ("gemini-cli", "tokenops_gemini", "chats/session-1-s1.jsonl", "chats/s1/agent.jsonl"),
        ("qwen-code", "tokenops_qwen", "chats/s1.jsonl", "subagents/s1/agent-1.jsonl"),
    ],
)
def test_gemini_and_qwen_find_a_sessions_subagents(load, tmp_path, plugin, reader, log, sub):
    load(plugin)
    chats = __import__(f"{reader}.chats", fromlist=["subagents"])
    for name in (log, sub, sub.replace("s1", "s2")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    assert [pathlib.Path(p) for p in chats.subagents(str(tmp_path / log), "s1")] == [tmp_path / sub]
    assert chats.subagents("", "s1") == [] and chats.subagents(str(tmp_path / log), "") == []


@pytest.mark.parametrize(
    ("usd", "text"), [(0, "$0.00"), (0.0023, "$0.0023"), (0.01, "$0.01"), (5, "$5.00")]
)
def test_an_amount_under_a_cent_is_not_shown_as_zero(caps, usd, text):
    assert caps._money(usd) == text
