"""scripts/build-listing-bundles.py: each bundle has the shape its official catalog accepts."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import tarfile
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "build_bundles", ROOT / "scripts" / "build-listing-bundles.py"
)
bundles = importlib.util.module_from_spec(_spec)
sys.modules["build_bundles"] = bundles  # dataclasses looks its module up
_spec.loader.exec_module(bundles)


def test_claude_code_is_a_plugin_at_the_top_with_no_lfs(tmp_path: pathlib.Path) -> None:
    folder = bundles.build("claude-code", tmp_path)
    assert (folder / ".claude-plugin" / "plugin.json").is_file()
    assert (folder / "hooks" / "hooks.json").is_file()
    assert (folder / "LICENSE").is_file()
    assert not list(folder.rglob(".gitattributes"))


def test_gemini_manifest_is_at_the_top_of_the_archive(tmp_path: pathlib.Path) -> None:
    archive = bundles.build("gemini-cli", tmp_path)
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert {"gemini-extension.json", "LICENSE", "hooks/hooks.json"} <= set(names)


def test_codex_has_no_hooks_and_no_saver(tmp_path: pathlib.Path) -> None:
    archive = bundles.build("codex", tmp_path)
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        manifest = json.loads(zipped.read(".codex-plugin/plugin.json"))
    assert "skills/doctor/SKILL.md" in names
    assert not [n for n in names if n.startswith(("hooks/", "skills/saver"))]
    assert "hooks" not in manifest
    assert "saver" not in json.dumps(manifest).lower()


def test_untracked_files_stay_out(tmp_path: pathlib.Path) -> None:
    stray = ROOT / "integrations" / "gemini-cli" / "stray-listing-test.log"
    stray.write_text("private", encoding="utf-8")
    try:
        bundles.build("gemini-cli", tmp_path)
    finally:
        stray.unlink()
    assert not (tmp_path / "gemini-cli" / stray.name).exists()


def test_same_commit_gives_the_same_zip(tmp_path: pathlib.Path) -> None:
    first = bundles.build("codex", tmp_path).read_bytes()
    assert bundles.build("codex", tmp_path).read_bytes() == first


def test_unknown_agent_is_an_error(tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit):
        bundles.main(["nope", "--out", str(tmp_path)])
