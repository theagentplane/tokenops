"""The savings the governor measures, the shareable card, and the settings readers."""

from __future__ import annotations

import pathlib
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "integrations" / "claude-code" / "scripts"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_cc", "tokenops_cli")
PRIVATE_TEXT = "SECRET-prompt C:/Users/me/acme"


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def core(tmp_path, monkeypatch):
    _purge()
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    yield
    _purge()


def _trim_one(chars: int = 400_000):
    from tokenops_core import governor, settings

    settings.save_config({"saver": True})
    event = governor.Event(
        governor.AFTER_TOOL,
        PRIVATE_TEXT,
        tool="Bash",
        tool_input={"command": PRIVATE_TEXT},
        tool_output="x" * chars,
        last=lambda: {"model": "claude-sonnet-4-5"},
    )
    return governor.handle(event, {governor.Can.OUTPUT})


def _diagnosis():
    from tokenops_core import doctor
    from tokenops_core.calls import Call, Prompt

    usage = {"input_tokens": 1000, "cache_creation_input_tokens": 400_000, "output_tokens": 10}
    call = Call(ts=1e9, cost=2.5, model="claude-sonnet-4-5", usage=usage, gap=7200.0)
    prompt = Prompt(
        session=PRIVATE_TEXT, project=PRIVATE_TEXT, ts=1e9, text=PRIVATE_TEXT, calls=[call]
    )
    prompt.cause = "CACHE EXPIRED"
    return doctor.build(7, [prompt], [prompt], 0, 0, None, [])


def test_only_tokens_taken_out_of_results_count_as_saved():
    from tokenops_core import governor

    assert governor.saved() == {"usd": 0, "tokens": 0, "outputs": 0}
    d = _trim_one()
    saved = governor.saved()
    assert saved["tokens"] == d.removed == (400_000 - len(d.output)) // 4
    assert saved["usd"] == pytest.approx(d.removed * 3 / 1e6, rel=1e-3)  # once, at input price
    assert "about $" in "\n".join(governor.status_lines())


def test_the_card_holds_nothing_private(tmp_path):
    from tokenops_core import card, governor

    _trim_one()
    d = _diagnosis()
    d.saved = governor.saved()
    picture = card.svg(d)
    ET.fromstring(picture)  # well formed
    for text in (picture, card.headline(d), card.top_cause(d)):
        assert "SECRET" not in text and "acme" not in text and "Users" not in text
    assert "TokenOps saved me about $" in picture and "this week" in picture
    assert "first message after a break" in card.top_cause(d)
    target = tmp_path / "mine.svg"
    assert str(target) in card.write(d, str(target)) and target.read_text("utf-8") == picture


def test_without_a_saving_the_card_claims_none():
    from tokenops_core import card

    assert "saved" not in card.headline(_diagnosis())


def test_a_card_that_cannot_be_written_says_so(tmp_path):
    from tokenops_core import card

    assert "Could not write" in card.write(_diagnosis(), str(tmp_path / "no" / "folder.svg"))


def test_saver_trim_sets_the_size_and_refuses_one_that_saves_nothing():
    from tokenops_core import cli, governor, settings

    settings.save_config({"saver": True})
    assert "2500 or more" in cli.saver_mode("trim 100", dict)
    assert governor.policies()["tool_output_cap"] == {"cap_tokens": 8000}
    cli.saver_mode("trim 3000", dict)
    assert governor.policies()["tool_output_cap"] == {"cap_tokens": 3000}
    assert _cap_kept_after(lambda: cli.saver_mode("trim off", dict)) is False


def _cap_kept_after(change) -> bool:
    from tokenops_core import governor

    change()
    return "tool_output_cap" in governor.policies()


def test_a_permission_rule_is_not_an_installed_tool(tmp_path):
    from tokenops_core import settings

    path = tmp_path / "opencode.jsonc"
    path.write_text(
        '{\n  // my rules\n  "permission": {"bash": {"rtk *": "allow"}},\n  "plugin": ["caveman"]\n}',
        encoding="utf-8",
    )
    text = settings.setup_text(str(path))
    assert "rtk" not in text and "caveman" in text
    assert settings.setup_text(str(tmp_path / "missing.json")) == ""


def test_a_long_headline_still_fits_the_card():
    from tokenops_core import card

    d = _diagnosis()
    d.days, d.saved = 30, {"usd": 1234.56, "tokens": 1, "outputs": 1}
    title = next(e for e in ET.fromstring(card.svg(d)) if e.get("font-weight") == "700")
    assert float(title.get("font-size")) * 0.5 * len(title.text) <= 576
