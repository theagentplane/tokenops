"""The skills saver: shorten what is never used, give it back once it is, respect your settings."""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "integrations" / "claude-code" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from tokenops_cc import skills  # noqa: E402
from tokenops_core import mcp_auto, settings  # noqa: E402

DAY = 86400
TEXT = "use this when " + "x" * 400


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("TOKENOPS_DEBUG", "1")
    monkeypatch.setattr(mcp_auto, "run_apart", lambda words, cwd: None)
    settings.save_config({"saver": True, "savers": {"skills": "on"}})
    (tmp_path / "claude" / "projects" / "p").mkdir(parents=True)
    return tmp_path / "claude"


def stamp(days_ago):
    return dt.datetime.fromtimestamp(time.time() - days_ago * DAY, dt.timezone.utc).isoformat()


def log(home, *lines, name="s"):
    path = home / "projects" / "p" / f"{name}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(line) + "\n" for line in lines)
    return path


def listing(days_ago, *names, short=()):
    content = "\n".join(f"- {n}" if n in short else f"- {n}: {TEXT}" for n in names)
    a = {"type": "skill_listing", "names": list(names), "content": content}
    return {"type": "attachment", "timestamp": stamp(days_ago), "attachment": a}


def ran(name, days_ago=0):
    use = {"type": "tool_use", "name": "Skill", "input": {"skill": name}}
    return {"type": "assistant", "timestamp": stamp(days_ago), "message": {"content": [use]}}


def typed(name):
    text = f"<command-name>/{name}</command-name>"
    return {"type": "user", "timestamp": stamp(0), "message": {"content": text}}


def config(home):
    path = home / "settings.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def session():
    skills.scan()
    return skills.at_start("")


def test_shortens_only_the_unused(home):
    log(home, listing(20, "pdf", "run", "init", "tokenops:doctor"), ran("run"), typed("init"))
    log(home, listing(3, "pdf", "new"), name="later")
    note = session()
    assert config(home) == {"skillOverrides": {"pdf": "name-only"}}
    assert "1 skill you" in note and "from your next session" in note
    assert session() == ""


def test_keeps_a_setting_you_made(home):
    (home / "settings.json").write_text('{"model": "opus", "skillOverrides": {"pdf": "on"}}')
    log(home, listing(20, "pdf", "docx"))
    session()
    assert config(home) == {"model": "opus", "skillOverrides": {"pdf": "on", "docx": "name-only"}}


def test_a_used_skill_gets_its_description_back(home):
    log(home, listing(20, "pdf", "docx"))
    session()
    log(home, listing(0, "pdf", "docx", short=("pdf", "docx")), ran("pdf"), name="next")
    assert "lists pdf with a description again" in skills.at_start("")
    assert config(home) == {"skillOverrides": {"docx": "name-only"}}


def test_used_between_the_scan_and_the_session(home):
    log(home, listing(20, "pdf"))
    skills.scan()
    log(home, ran("pdf"), name="next")
    assert skills.at_start("") == ""
    assert config(home) is None


def test_a_use_in_a_subagent_counts(home):
    log(home, listing(20, "pdf"))
    sub = home / "projects" / "p" / "s" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text(json.dumps(ran("pdf")) + "\n")
    assert session() == ""


def test_changed_by_you_is_left_alone(home):
    log(home, listing(20, "pdf"))
    session()
    (home / "settings.json").write_text("{}")
    assert session() == "" and session() == ""
    assert config(home) == {}


def test_restore_all_leaves_no_trace(home):
    log(home, listing(20, "pdf", "docx", "xlsx"))
    session()
    assert "docx" in skills.command([])
    assert "docx, pdf, xlsx" in skills.command(["restore", "all"])
    assert config(home) is None  # the file was TokenOps' own
    assert session() == ""  # left alone
    assert "not shortened any" in skills.command(["restore", "all"])


def test_restore_one(home):
    (home / "settings.json").write_text('{"model": "opus"}')
    log(home, listing(20, "pdf", "docx"))
    session()
    assert "Say which" in skills.command(["restore", "nope"])
    skills.command(["restore", "/pdf"])
    assert config(home) == {"model": "opus", "skillOverrides": {"docx": "name-only"}}
    skills.command(["restore", "docx"])
    assert config(home) == {"model": "opus"}


def test_does_not_touch_settings_it_cannot_rewrite(home):
    (home / "settings.json").write_text('{\n  // mine\n  "model": "opus"\n}')
    log(home, listing(20, "pdf"))
    assert session() == ""
    assert "// mine" in (home / "settings.json").read_text()


@pytest.mark.parametrize("off", [{"saver": False, "savers": {"skills": "on"}}, {"saver": True}])
def test_off(home, off):
    settings.save_config(off)
    log(home, listing(20, "pdf"))
    assert session() == ""
    assert config(home) is None
    assert "pdf: ~" in skills.command([])


def test_says_what_it_cannot_reach(home):
    log(home, listing(20, "acme:deploy"))
    out = skills.command([])
    assert "does not reach plugin skills" in out and "acme:deploy" in out


def test_an_account_skill_goes_by_its_full_name(home):
    (home / "settings.json").write_text('{"skillOverrides": {"docs": "on"}}')
    log(home, listing(20, "anthropic-skills:docs", "anthropic-skills:pdf"))
    session()
    mine = {"docs": "on"}
    assert config(home) == {"skillOverrides": {**mine, "anthropic-skills:pdf": "name-only"}}
    skills.command(["restore", "pdf"])
    assert config(home) == {"skillOverrides": mine}


def test_an_old_line_in_a_log_still_in_use_does_not_count(home):
    log(home, listing(60, "pdf", "gone"), ran("pdf", days_ago=40), listing(1, "pdf"))
    session()
    assert config(home) == {"skillOverrides": {"pdf": "name-only"}}


def test_a_skill_listed_with_an_alias(home):
    line = listing(20, "ship-local", "run-local")
    a = line["attachment"]
    a["content"] = f"- ship-local (ship): {TEXT}\n- run-local (go): {TEXT}"
    log(home, line, typed("go"))
    session()
    assert config(home) == {"skillOverrides": {"ship-local": "name-only"}}


def test_a_command_in_tool_output_is_not_a_use(home):
    result = {"type": "tool_result", "content": "<command-name>/pdf</command-name>"}
    log(home, listing(20, "pdf"), {**typed("x"), "message": {"content": [result]}})
    session()
    assert config(home) == {"skillOverrides": {"pdf": "name-only"}}


def test_a_projects_own_skills_keep_their_descriptions(home, tmp_path):
    repo = tmp_path / "repo"
    (repo / ".claude" / "skills" / "deploy").mkdir(parents=True)
    (repo / ".claude" / "skills" / "deploy" / "SKILL.md").write_text("x")
    (repo / "src").mkdir()
    log(home, {**listing(20, "deploy", "pdf"), "cwd": str(repo / "src")})
    log(home, listing(20, "deploy"), name="elsewhere")
    session()
    assert config(home) == {"skillOverrides": {"pdf": "name-only"}}


def test_a_use_in_another_project_counts(home):
    log(home, listing(20, "pdf", "docx"))
    other = home / "projects" / "other"
    other.mkdir()
    (other / "s.jsonl").write_text(json.dumps(ran("pdf")) + "\n")
    session()
    assert config(home) == {"skillOverrides": {"docx": "name-only"}}
