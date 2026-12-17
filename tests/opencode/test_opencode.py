"""opencode plugin: reading opencode's session database, pricing, the doctor and the saver hooks."""

from __future__ import annotations

import json
import pathlib
import sqlite3
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "opencode"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_opencode", "tokenops_cli")
MODEL = "claude-sonnet-5-5"
T0 = 1_797_400_000_000  # ms, 2026-12-16


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the plugin's copy of the core, fresh for each test, on an empty database."""
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("OPENCODE_DB", str(tmp_path / "opencode.db"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    yield
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


class DB:
    """A small opencode.db with the tables and JSON shapes opencode 1.19 writes."""

    def __init__(self, path: pathlib.Path):
        self.con = sqlite3.connect(path)
        self.con.executescript(
            """
            create table session (id text primary key, project_id text, parent_id text,
              directory text, time_created integer, time_updated integer);
            create table message (id text primary key, session_id text, time_created integer,
              time_updated integer, data text);
            create table part (id text primary key, message_id text, session_id text,
              time_created integer, time_updated integer, data text);
            """
        )
        self.n = 0

    def session(self, sid: str, parent: str | None = None, directory: str = "C:/work/shop"):
        self.con.execute(
            "insert into session values (?, 'p', ?, ?, ?, ?)", (sid, parent, directory, T0, T0)
        )

    def _id(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}_{self.n:04d}"

    def typed(self, sid: str, at: int, text: str, synthetic: bool = False) -> None:
        mid = self._id("msg")
        data = {"role": "user", "time": {"created": at}}
        self.con.execute(
            "insert into message values (?, ?, ?, ?, ?)", (mid, sid, at, at, json.dumps(data))
        )
        part = {"type": "text", "text": text, **({"synthetic": True} if synthetic else {})}
        self.con.execute(
            "insert into part values (?, ?, ?, ?, ?, ?)",
            (self._id("prt"), mid, sid, at, at, json.dumps(part)),
        )

    def reply(self, sid, at, inp, read=0, write=0, out=100, reasoning=0, tool=None):
        mid = self._id("msg")
        tokens = {
            "input": inp,
            "output": out,
            "reasoning": reasoning,
            "cache": {"read": read, "write": write},
        }
        data = {
            "role": "assistant",
            "modelID": MODEL,
            "tokens": tokens,
            "time": {"created": at, "completed": at + 2000},
        }
        self.con.execute(
            "insert into message values (?, ?, ?, ?, ?)", (mid, sid, at, at, json.dumps(data))
        )
        if tool:
            name, args, output = tool
            part = {
                "type": "tool",
                "tool": name,
                "state": {"status": "completed", "input": args, "output": output},
            }
            self.con.execute(
                "insert into part values (?, ?, ?, ?, ?, ?)",
                (self._id("prt"), mid, sid, at, at, json.dumps(part)),
            )
        self.con.execute("update session set time_updated = ? where id = ?", (at, sid))

    def close(self):
        self.con.commit()
        self.con.close()


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "opencode.db")
    yield d
    d.con.close()


def _rates():
    from tokenops_core.prices import price_for

    return price_for(MODEL)[0]


def test_session_is_read_and_priced(db):
    from tokenops_core.prices import CACHE_WRITE_5M
    from tokenops_core.sessions import prompts
    from tokenops_opencode import store

    db.session("s1")
    db.typed("s1", T0, "add the cart page")
    db.reply(
        "s1",
        T0 + 1000,
        10_000,
        write=2_000,
        out=300,
        reasoning=200,
        tool=("bash", {"command": "git status"}, "x" * 400),
    )
    db.reply(
        "s1", T0 + 5000, 500, read=12_000, out=50, tool=("read", {"filePath": "a.py"}, "y" * 100)
    )
    db.typed("s1", T0 + 9000, "TokenOps doctor\n\nWhy am I hitting my limit?")  # a report it showed
    db.close()

    events, (tool, rtk) = store.read("s1")
    found = prompts(events, "s1", "shop", set())
    assert [p.text for p in found] == ["add the cart page"]
    assert len(found[0].calls) == 2
    p = _rates()
    want = (
        10_500 * p["input"]
        + 2_000 * CACHE_WRITE_5M * p["input"]
        + 550 * p["output"]
        + 12_000 * p["cache_read"]
    ) / 1e6
    assert found[0].cost == pytest.approx(want)
    assert (tool, rtk) == (500, 400)  # only the shell command's output is RTK's to compact


def test_subagent_sessions_are_counted_but_their_prompts_are_not_typed(db):
    from tokenops_opencode import store

    db.session("main")
    db.session("child", parent="main")
    db.typed("main", T0, "review the PR")
    db.reply("main", T0 + 1000, 5_000)
    db.typed("child", T0 + 2000, "You are a reviewer subagent...")
    db.reply("child", T0 + 3000, 8_000)
    db.close()
    _, prompts, _, _ = store.find(36500, 3)
    assert sorted((p.text, len(p.calls)) for p in prompts) == [("", 1), ("review the PR", 1)]
    assert all(c.sub for p in prompts if not p.text for c in p.calls)


def test_missing_database_gives_an_empty_report():
    import tokenops_cli

    d = tokenops_cli.diagnose(7, 3)
    assert d.prompts == []


def test_doctor_report_names_opencode_commands(db):
    import tokenops_cli
    from tokenops_core.doctor import render

    db.session("s1")
    db.typed("s1", T0, "add the cart page")
    db.reply("s1", T0 + 1000, 120_000, write=0)
    db.close()
    text = render(tokenops_cli.diagnose(36500, 3))
    assert "Why am I hitting my limit?" in text and "add the cart page" in text
    assert "/tokenops-saver on" in text


def test_guard_holds_once_after_the_cache_expired(db):
    from tokenops_core import settings
    from tokenops_opencode import hooks

    settings.save_config({"saver": True})
    db.session("s1")
    db.typed("s1", T0, "go")
    db.reply("s1", T0, 1_000, read=150_000, write=50_000)
    db.close()
    later = T0 / 1000 + 3600
    held = hooks.prompt({"session_id": "s1", "prompt": "go on"}, now=later)
    assert held and held["block"].startswith("TokenOps: this session's cache expired")
    assert hooks.prompt({"session_id": "s1", "prompt": "go on"}, now=later) is None  # sent again
    assert hooks.prompt({"session_id": "s1", "prompt": "go on"}, now=T0 / 1000 + 60) is None


def test_saver_off_does_nothing(db):
    from tokenops_opencode import hooks

    db.session("s1")
    db.reply("s1", T0, 1_000, read=150_000)
    db.close()
    assert hooks.prompt({"session_id": "s1", "prompt": "hi"}, now=T0 / 1000 + 3600) is None
    big = {"session_id": "s1", "tool_name": "read", "tool_input": {}, "tool_output": "x" * 200_000}
    assert hooks.after_tool(big) is None


def test_rtk_rewrites_shell_commands(monkeypatch):
    from tokenops_core import settings
    from tokenops_opencode import hooks

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True})
    payload = {"session_id": "s1", "tool_name": "bash", "tool_input": {"command": "git status"}}
    assert hooks.before_tool(payload) == {"tool_input": {"command": "rtk git status"}}
    assert hooks.before_tool({**payload, "tool_input": {"command": "cat a.py"}}) is None
    assert hooks.before_tool({**payload, "tool_name": "read"}) is None


def test_rtk_set_up_in_opencode_itself_is_not_doubled(tmp_path, monkeypatch):
    from tokenops_opencode import hooks

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    cfg = tmp_path / "config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.jsonc").write_text('{"plugin": ["opencode-rtk"]}', encoding="utf-8")
    assert hooks.active_savers() == ["rtk"]
    assert hooks.rtk_status().startswith("off (RTK is set up in opencode itself")


def test_oversized_tool_output_is_trimmed(db):
    from tokenops_core import settings
    from tokenops_opencode import hooks

    settings.save_config({"saver": True})
    db.session("s1")
    db.close()
    lines = "\n".join(f"line {i} " + "word " * 20 for i in range(4000))
    out = hooks.after_tool(
        {
            "session_id": "s1",
            "tool_name": "read",
            "tool_input": {"filePath": "big.log"},
            "tool_output": lines,
        }
    )
    assert out and len(out["output"]) < len(lines) / 4
    assert out["output"].startswith("line 0")


def test_hook_entry_point_fails_open():
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "Prompt"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "")


def test_cli_runs_as_a_script(db):
    db.session("s1")
    db.close()
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_cli.py"), "saver", "status"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and r.stdout.startswith(
        "Saver mode is off. Turn it on with /tokenops-saver on"
    )


def test_plugin_package_registers_the_three_commands():
    pkg = json.loads((EXT / "package.json").read_text(encoding="utf-8"))
    assert pkg["type"] == "module" and pkg["main"] == "index.js"
    js = (EXT / "index.js").read_text(encoding="utf-8")
    for name in ("tokenops-doctor", "tokenops-saver", "tokenops-prices"):
        assert f'"{name}"' in js
    for hook in (
        "command.execute.before",
        "chat.message",
        "tool.execute.before",
        "tool.execute.after",
        "experimental.chat.messages.transform",
    ):
        assert f'"{hook}"' in js
