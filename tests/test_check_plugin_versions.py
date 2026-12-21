"""scripts/check-plugin-versions.py: a release fails when a plugin changed but kept its version."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_versions", ROOT / "scripts" / "check-plugin-versions.py"
)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _write_version(repo: pathlib.Path, plugin: str, version: str) -> None:
    for rel in check.PLUGINS[plugin]:
        path = repo / "integrations" / plugin / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith(".toml"):
            path.write_text(f'[project]\nname = "x"\nversion = "{version}"\n', encoding="utf-8")
        else:
            path.write_text(json.dumps({"name": "tokenops", "version": version}), encoding="utf-8")


def _set_package(repo: pathlib.Path, version: str) -> None:
    path = repo / "src" / "tokenops" / "_version.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'__version__ = "{version}"\n', encoding="utf-8")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository with every plugin at 0.1.0, tagged v1.0.0."""
    _git(tmp_path, "init", "-q")
    for plugin in check.PLUGINS:
        _write_version(tmp_path, plugin, "0.1.0")
        (tmp_path / "integrations" / plugin / "hook.py").write_text("x = 1\n", encoding="utf-8")
    _set_package(tmp_path, "1.0.0")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "init")
    _git(tmp_path, "tag", "v1.0.0")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    return tmp_path


def _change(repo: pathlib.Path, plugin: str) -> None:
    (repo / "integrations" / plugin / "hook.py").write_text("x = 2\n", encoding="utf-8")


def test_passes_when_nothing_changed(repo, capsys):
    _set_package(repo, "1.1.0")
    assert check.main([]) == 0
    assert "unchanged since v1.0.0" in capsys.readouterr().out


def test_release_fails_when_a_changed_plugin_keeps_its_version(repo, capsys):
    _set_package(repo, "1.1.0")
    _change(repo, "codex")
    assert check.main([]) == 1
    out = capsys.readouterr().out
    assert "::error::codex: files changed since v1.0.0 but its version is still 0.1.0" in out


def test_release_passes_once_the_changed_plugin_is_bumped(repo, capsys):
    _set_package(repo, "1.1.0")
    _change(repo, "codex")
    _write_version(repo, "codex", "0.2.0")
    assert check.main([]) == 0
    assert "codex        0.1.0 -> 0.2.0" in capsys.readouterr().out


def test_between_releases_it_only_notes(repo, capsys):
    _change(repo, "pi")  # package still 1.0.0, which is tagged: not a release
    assert check.main([]) == 0
    assert "note: pi:" in capsys.readouterr().out
    assert check.main(["--strict"]) == 1


def test_version_files_of_one_plugin_must_agree(repo, capsys):
    _set_package(repo, "1.1.0")
    _change(repo, "claude-code")
    path = repo / "integrations" / "claude-code" / ".claude-plugin" / "plugin.json"
    path.write_text(json.dumps({"version": "0.2.0"}), encoding="utf-8")
    assert check.main([]) == 1
    assert "claude-code: its version files disagree" in capsys.readouterr().out


def test_compares_with_the_last_tag_below_the_package_version(repo, capsys):
    _change(repo, "gemini-cli")
    _write_version(repo, "gemini-cli", "0.2.0")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "release")
    _set_package(repo, "1.1.0")
    _git(repo, "tag", "v1.1.0")
    _git(repo, "tag", "v9.0.0")  # a tag above the package version is ignored
    _set_package(repo, "1.2.0")
    assert check.main([]) == 0
    assert "Plugins since v1.1.0" in capsys.readouterr().out


def test_every_plugin_folder_is_checked():
    folders = {p.name for p in (ROOT / "integrations").iterdir() if p.is_dir() and p.name != "core"}
    assert folders == set(check.PLUGINS)
    for plugin, files in check.PLUGINS.items():
        versions = {check.version_at(None, f"integrations/{plugin}/{f}") for f in files}
        assert len(versions) == 1 and None not in versions, plugin
