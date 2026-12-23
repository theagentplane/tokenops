"""scripts/build-listing-bundles.py: each bundle has the shape its official catalog accepts."""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import zipfile
from datetime import datetime, timedelta, timezone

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


def _codex_report(plugin: pathlib.Path, home: pathlib.Path) -> str:
    """The doctor report of the Codex plugin in ``plugin``, for a session with a long break."""
    start = datetime.now(timezone.utc) - timedelta(hours=5)

    def at(minutes: int) -> str:
        return (start + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")

    lines = []
    for i, (minutes, cached) in enumerate([(0, 0), (1, 110_000), (120, 0)]):
        item = {"type": "UserMessage", "content": [{"type": "text", "text": "fix the test"}]}
        typed = {"type": "item_completed", "item": item}
        lines.append({"type": "event_msg", "timestamp": at(minutes), "payload": typed})
        usage = {"input_tokens": 120_000, "cached_input_tokens": cached, "output_tokens": 100}
        record = {"response_id": f"r{i}", "model": "gpt-6-sol", "usage": usage}
        lines.append({"type": "token_usage_record", "timestamp": at(minutes), "payload": record})
    log = home / "sessions" / f"{start:%Y/%m/%d}" / f"rollout-{start:%Y-%m-%dT%H-%M-%S}-x.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    env = {**os.environ, "CODEX_HOME": str(home), "TOKENOPS_DATA": str(home / "data")}
    cli = [sys.executable, str(plugin / "scripts" / "tokenops_cli.py")]
    return subprocess.run(
        [*cli, "doctor", "7", "--format", "markdown"],
        env={**env, "PYTHONIOENCODING": "utf-8"},
        cwd=home,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout


def test_codex_readme_skills_and_report_do_not_offer_saver_mode(tmp_path: pathlib.Path) -> None:
    bundles.build("codex", tmp_path)
    folder = tmp_path / "codex"
    for path in [folder / "README.md", *folder.glob("skills/*/SKILL.md")]:
        assert "saver" not in path.read_text(encoding="utf-8").lower(), path
    source = ROOT / "integrations" / "codex"
    assert "$tokenops:saver on" in _codex_report(source, tmp_path / "home")
    packed = _codex_report(folder, tmp_path / "home")
    assert "expensive prompt" in packed
    assert "saver" not in packed.lower()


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
