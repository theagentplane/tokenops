"""send-diagnostics: nothing from the logs leaks, nothing goes out unreviewed, and only to the form."""

from __future__ import annotations

import io
import json
import pathlib
import re
import sys
import time
import urllib.parse

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "integrations" / "claude-code" / "scripts"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_cc", "tokenops_cli")
#: Everything a session log or an action could give away, each findable in the payload's text.
SECRETS = {
    "prompt": "zebraprompt",
    "output": "quaggaoutput",
    "command": "lemurcommand",
    "path": "ocelotfolder",
    "file": "badgerfile.py",
    "project": "walrusproject",
    "session": "narwhalsession",
    "tool": "mcp__puffinserver__gnutool",
    "model": "claude-opus-5-5-yakdeployment",
}


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


@pytest.fixture
def cli(tmp_path, monkeypatch):
    _purge()
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    monkeypatch.setenv("PATH", "")  # no RTK
    monkeypatch.delenv("TOKENOPS_RTK", raising=False)
    monkeypatch.delenv("TOKENOPS_DIAGNOSTICS_FORM", raising=False)
    import tokenops_cli

    yield tokenops_cli
    _purge()


@pytest.fixture
def run(cli, capsys):
    def _run(*words: str) -> str:
        cli.main(["send-diagnostics", *words])
        return capsys.readouterr().out

    return _run


@pytest.fixture
def form(cli, monkeypatch):
    """A stand-in for the network: the requests that would have gone out."""
    from tokenops_core import form as module

    sent = []

    class Opener:
        status = 200

        def open(self, request, timeout):
            sent.append(request)
            answer = io.BytesIO(b"thanks")
            answer.status = self.status
            return answer

    opener = Opener()
    monkeypatch.setattr(module.urllib.request, "build_opener", lambda *_: opener)
    opener.sent = sent
    return opener


def _log(tmp_path, sid: str, usd_per_prompt: float, calls: int = 1) -> str:
    """One session of two prompts, with a secret in every place a log has room for one."""
    folder = tmp_path / "claude" / "projects" / f"C--{SECRETS['path']}-{SECRETS['project']}"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    lines = []
    for n in range(2):
        lines.append(
            {
                "type": "user",
                "timestamp": stamp,
                "cwd": f"C:/{SECRETS['path']}/{SECRETS['project']}",
                "message": {"role": "user", "content": SECRETS["prompt"]},
            }
        )
        for k in range(calls):
            tool = {"type": "tool_use", "id": f"{sid}{n}{k}", "name": SECRETS["tool"]}
            tool["input"] = {"command": f"{SECRETS['command']} {SECRETS['file']}"}
            usage = {"input_tokens": round(usd_per_prompt / 4.0 * 1e6), "output_tokens": 10}
            reply = {"id": f"m{sid}{n}{k}", "role": "assistant", "model": SECRETS["model"]}
            reply.update(content=[tool], usage=usage)
            lines.append({"type": "assistant", "timestamp": stamp, "message": reply})
            result = {"type": "tool_result", "tool_use_id": tool["id"], "content": "x"}
            result["content"] = SECRETS["output"] * 20
            lines.append({"type": "user", "timestamp": stamp, "message": {"content": [result]}})
    path = folder / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    return str(path)


def _work(tmp_path) -> None:
    """A window of use: both halves of an A/B, a trim of a private tool, and a second look at it."""
    from tokenops_core import diagnostics, governor, settings

    window = settings.read_json(diagnostics.WINDOW)  # the logs' clock has whole seconds only
    settings.write_json(diagnostics.WINDOW, {**window, "start": window["start"] - 60})
    settings.save_config({"saver": True, "savers": {"trim": "ab", "rtk": "on"}})
    for i in range(10):
        for side, calls in (("on", 2), ("off", 1)):
            sid = f"{SECRETS['session']}{side}{i}"
            log = _log(tmp_path, sid, 1.0, calls)
            arms = {"trim": side == "on"}
            settings.save_session(sid, {"arms": arms, "transcript_path": log})
    can = {governor.Can.OUTPUT, governor.Can.CONTEXT}
    event = governor.Event(
        governor.AFTER_TOOL,
        f"{SECRETS['session']}on0",
        tool=SECRETS["tool"],
        tool_input={"path": f"{SECRETS['path']}/{SECRETS['file']}"},
        tool_output=SECRETS["output"] * 5000,
        last=lambda: {"model": SECRETS["model"]},
    )
    assert governor.handle(event, can).output
    event.tool_output = SECRETS["output"]
    event.tool_input = {"file": SECRETS["file"], "lines": "1-20"}
    governor.handle(event, can)


def test_the_payload_holds_nothing_from_the_logs(run, tmp_path):
    run("start", "7d")
    _work(tmp_path)
    table = run("review")
    text = (tmp_path / "data" / "diagnostics-review.json").read_text(encoding="utf-8")
    logs = (tmp_path / "data" / "actions.jsonl").read_text(encoding="utf-8").lower()
    for secret in SECRETS.values():
        for part in re.findall(r"[a-z]{5,}", secret):
            if part not in ("claude",):
                assert part not in text.lower(), part
                assert part not in table.lower(), part
    for secret in ("prompt", "output", "command", "path", "file", "tool"):
        assert SECRETS[secret].lower() not in logs  # nor does the local action log keep it

    data = json.loads(text)
    assert data["agent"] == "claude-code" and data["models"] == {"opus": "75-100%"}
    assert data["sessions"] == "20-49" and data["prompts"] == "20-49"
    trim = next(p for p in data["policies"] if p["policy"] == "trim")
    rtk = next(p for p in data["policies"] if p["policy"] == "rtk")
    assert rtk["mode"] == "off"  # set to on, but this machine has no RTK to run
    assert trim["saved"] == "<$1"
    assert trim["acted"] == "1-4" and trim["tools"] == {"mcp": "1-4"}
    assert trim["seen"][0]["cause"] == "reread_after_trim"
    assert trim["ab"]["result"] == "costs" and trim["ab"]["change"] == "+50% or more"
    assert trim["ab"]["extra_cost_from"][0] == {"cause": "extra_turns", "share": "75-100%"}
    assert "extra cost from: extra turns" in table and "Not sent" in table
    assert "TELEMETRY.md" in table and "Nothing was sent" in table


@pytest.mark.parametrize("secret", [*SECRETS.values(), 12.34, 1234, "", None, ["x"], {"a": "b"}])
def test_no_field_takes_a_value_that_is_not_on_its_list(run, tmp_path, secret):
    from tokenops_core import payload

    run("start", "7d")
    _work(tmp_path)
    run("review")
    path = tmp_path / "data" / "diagnostics-review.json"
    good = json.loads(path.read_text(encoding="utf-8"))
    payload.check(good)

    def spots(node, trail=()):
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for key, value in items:
            yield (*trail, key)
            if isinstance(value, (dict, list)):
                yield from spots(value, (*trail, key))

    for trail in list(spots(good)):
        bad = json.loads(json.dumps(good))
        node = bad
        for key in trail[:-1]:
            node = node[key]
        node[trail[-1]] = secret
        with pytest.raises(ValueError) as e:
            payload.check(bad)
        assert len(str(secret)) < 4 or str(secret) not in str(e.value)
    with pytest.raises(ValueError):
        payload.check({**good, "note": "within 5%"})


def test_send_posts_exactly_the_five_reviewed_fields(run, form, tmp_path):
    from tokenops_core import form as module

    run("start", "7d")
    assert "Look at it first" in run("send") and not form.sent  # nothing unreviewed goes out
    _work(tmp_path)
    run("review")
    text = (tmp_path / "data" / "diagnostics-review.json").read_text(encoding="utf-8")
    out = run("send")
    assert len(form.sent) == 1
    request = form.sent[0]
    assert request.full_url == module.FORM["url"] and request.get_method() == "POST"
    body = urllib.parse.parse_qs(request.data.decode(), strict_parsing=True)
    data = json.loads(text)
    assert body == {
        module.FORM["schema_version"]: ["1"],
        module.FORM["agent"]: ["claude-code"],
        module.FORM["plugin_version"]: [data["plugin_version"]],
        module.FORM["submission_id"]: [data["submission_id"]],
        module.FORM["payload"]: [text],
    }
    assert dict(request.header_items()) == {"User-agent": "tokenops"}
    assert "Sent" in out and data["submission_id"] in out
    run("send")
    assert len(form.sent) == 1  # never twice


def test_do_not_track_refuses(run, form, tmp_path, monkeypatch):
    run("start", "7d")
    _work(tmp_path)
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert "cannot be sent" in run("review")
    assert "DO_NOT_TRACK" in run("send") and not form.sent
    monkeypatch.setenv("DO_NOT_TRACK", "0")
    assert "Sent" in run("send")


def test_without_a_form_it_is_only_saved_here(run, form, tmp_path, monkeypatch):
    run("start", "7d")
    run("review")
    for value in ("{}", "not json", '{"url": "https://evil.example/formResponse"}'):
        monkeypatch.setenv("TOKENOPS_DIAGNOSTICS_FORM", value)
        assert "no form is configured. Saved locally" in run("send")
    assert not form.sent and len(list((tmp_path / "data/diagnostics-outbox").iterdir())) == 1


def test_a_failed_or_tampered_send_says_so_and_keeps_the_review(run, form, tmp_path):
    run("start", "7d")
    run("review")
    form.status = 302
    assert "Not sent: the form answered HTTP 302" in run("send")
    path = tmp_path / "data" / "diagnostics-review.json"
    path.write_text(path.read_text(encoding="utf-8").replace("claude-code", "my-agent"))
    sent = len(form.sent)
    assert "was changed" in run("send") and len(form.sent) == sent
    run("discard")
    assert not path.exists() and "No diagnostics window" in run("review")


def test_the_window_is_bounded_and_announced_once(run, cli, capsys):
    from tokenops_cc import ab
    from tokenops_core import diagnostics, settings

    for words in ("0d", "31d", "soon"):
        assert "from 1d to 30d" in run("start", words)
    assert "7 days" in run("start")
    assert diagnostics.ready_note() == ""
    window = settings.read_json(diagnostics.WINDOW)
    settings.write_json(diagnostics.WINDOW, {**window, "end": time.time() - 1})
    note = ab.session_start({"session_id": "s", "transcript_path": "t"})
    assert "/tokenops:send-diagnostics review" in note["systemMessage"]
    assert ab.session_start({"session_id": "s2", "transcript_path": "t"}) is None


def test_a_payload_too_large_for_the_form_loses_detail_not_meaning(run, tmp_path, monkeypatch):
    from tokenops_core import payload

    run("start", "7d")
    _work(tmp_path)
    run("review")
    good = json.loads((tmp_path / "data/diagnostics-review.json").read_text(encoding="utf-8"))
    assert len(json.dumps(good)) < 6000  # an ordinary one is far below the limit
    monkeypatch.setattr(payload, "LIMIT", len(payload.encode(good)) - 50)
    short = json.loads(payload.encode(good))
    payload.check(short)
    assert short["shortened"] is True and len(short["policies"]) == len(good["policies"])


def test_telemetry_md_names_every_field_and_cause():
    _purge()
    sys.path.insert(0, str(SCRIPTS))
    try:
        from tokenops_core import payload
    finally:
        sys.path.remove(str(SCRIPTS))
    text = (ROOT / "TELEMETRY.md").read_text(encoding="utf-8")
    words = [*payload.ALLOWED, *payload._POLICY, *payload.SEEN, *payload.IN_AB]
    words += payload.TOP_CAUSES.values()
    assert [w for w in words if f"`{w}`" not in text] == []
    _purge()


def test_side_effects_are_noticed_only_soon_after(cli):
    from tokenops_core import governor, guard, settings

    settings.save_config({"saver": True})
    can = {governor.Can.BLOCK, governor.Can.COMMAND}

    def causes():
        return [r["cause"] for r in governor.recent(1) if "cause" in r]

    old = {"ts": time.time() - 9999, "model": "claude-opus-5-5", "context": 10**6, "ttl": 3600}
    prompt = governor.Event(governor.PROMPT, "s", last=lambda: old)
    assert guard.MIN_CONTEXT_TOKENS < old["context"]
    assert governor.handle(prompt, can).block
    governor.handle(prompt, can)
    governor.handle(prompt, can)
    assert causes() == ["held_prompt_resent"]
    governor.rtk.for_session = lambda sid, cmd, ps=False: f"rtk {cmd}" if "status" in cmd else None
    for c in ("git status", "ls", "git status", *["ls"] * 6, "git status"):
        governor.handle(governor.Event(governor.BEFORE_TOOL, "s", command=c), can)
    assert causes()[1:] == ["retry_after_rewrite"]
