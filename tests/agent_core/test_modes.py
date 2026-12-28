"""Each saver's setting: on, off or ab, from the settings file or the saver command."""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODS = (
    *("tokenops_core", "tokenops_engine", "tokenops_agy", "tokenops_copilot", "tokenops_cli"),
    "tokenops_cursor",
)


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


@pytest.fixture
def load(tmp_path, monkeypatch):
    """Load one plugin's copy of the core, with empty settings."""
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))

    def _load(plugin: str, package: str = ""):
        _purge()
        monkeypatch.syspath_prepend(str(ROOT / "integrations" / plugin / "scripts"))
        if package:
            __import__(package)
        from tokenops_core import cli, modes, settings

        return cli, modes, settings

    yield _load
    _purge()


def test_set_changes_one_saver_by_any_of_its_names(load):
    cli, modes, settings = load("claude-code")
    for typed, name in (("rtk", "rtk"), ("loop-guard", "loop_guard"), ("tool_output_cap", "trim")):
        for value in ("off", "ab", "on"):
            assert "cannot" not in cli.saver_mode(f"set {typed} {value}", dict)
            assert modes.mode(name) == value
    cli.saver_mode("set rtk,trim off", dict)
    assert modes.mode("rtk") == modes.mode("trim") == "off"
    cli.saver_mode("trim 3000", dict)
    assert modes.mode("trim") == "on"
    assert "No saver called" in cli.saver_mode("set nope off", dict)
    assert "never skipped at random" in cli.saver_mode("set cap ab", dict)
    assert "Set an amount first" in cli.saver_mode("set cap on", dict)


def test_a_file_edited_by_hand_is_read_and_a_broken_one_is_kept(load, tmp_path):
    cli, modes, settings = load("claude-code")
    path = tmp_path / "config.json"
    path.write_text('{"saver":true, "savers": {"rtk": false, "trim": "ab", "prune": "wat"}}')
    assert [modes.mode(n) for n in ("rtk", "trim", "prune", "loop_guard")] == [
        "off",
        "ab",
        "off",
        "on",
    ]
    path.write_text('{"saver": true,,}')
    assert "not valid JSON" in cli.saver_mode("set rtk on", dict)
    assert path.read_text() == '{"saver": true,,}'


def test_what_earlier_versions_wrote_still_counts(load):
    _, modes, settings = load("claude-code")
    settings.save_config(
        {
            "saver": True,
            "decisions": {"rtk": "off"},
            "policies": {"progress_guard": None, "tool_output_prune": {}},
        }
    )
    assert [modes.mode(n) for n in ("rtk", "loop_guard", "prune", "trim")] == [
        "off",
        "off",
        "on",
        "on",
    ]


@pytest.mark.parametrize(
    "plugin, package, missing",
    [
        ("antigravity", "tokenops_agy", {"trim", "loop_guard", "prune", "caveman", "keepwarm"}),
        ("copilot-cli", "tokenops_copilot", {"resume_guard", "cap", "caveman", "keepwarm"}),
        ("cursor", "tokenops_cursor", {"caveman", "mcp", "keepwarm"}),
        ("claude-code", "", set()),
    ],
)
def test_a_saver_the_agent_cannot_run_says_why(load, plugin, package, missing):
    cli, modes, _ = load(plugin, package)
    own = {"skills"} if package else set()  # savers of the Claude Code plugin alone
    assert {n for n in modes.SAVERS if modes.why_not(n)} == missing | own
    for name in missing:
        assert "cannot run" in cli.saver_mode(f"set {name} on", dict)
        assert modes.mode(name) == "off"
