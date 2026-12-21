#!/usr/bin/env python3
"""Fail a release when an agent plugin changed but its version did not.

Agents decide whether to update a plugin from its version: Claude Code says "already at the latest
version" while the version is unchanged, so its users never get the fix (b8, b12). So every release
must bump the version of each plugin whose files changed since the last release.

The check compares each plugin folder with the last release tag (the highest ``vX.Y.Z`` tag before
the version in ``src/tokenops/_version.py``). It only acts while a release is being prepared, that is
when ``_version.py`` is ahead of that tag; between releases it reports and passes. ``--base`` picks the
tag to compare with, and ``--strict`` checks even when no release is being prepared.

Run ``python scripts/check-plugin-versions.py`` before opening a release PR. CI runs it on every PR
and the Release workflow runs it before tagging. Needs the release tags (``git fetch --tags``).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Plugin folder -> the files that hold its version (all must agree), relative to the folder.
PLUGINS: dict[str, tuple[str, ...]] = {
    "claude-code": (".claude-plugin/plugin.json", "pyproject.toml"),
    "codex": (".codex-plugin/plugin.json",),
    "gemini-cli": ("gemini-extension.json",),
    "antigravity": ("plugin.json",),
    "opencode": ("package.json",),
    "copilot-cli": ("plugin.json",),
    "qwen-code": ("qwen-extension.json",),
    "pi": ("package.json",),
    "cursor": (".cursor-plugin/plugin.json",),
}

TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True)
    return out.stdout


def parse_version(text: str, name: str) -> str:
    if name.endswith(".toml"):
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return match[1] if match else "?"
    return str(json.loads(text)["version"])


def version_at(ref: str | None, path: str) -> str | None:
    """The version in ``path`` at ``ref`` (None: the working tree); None when the file is missing."""
    try:
        text = (
            (ROOT / path).read_text(encoding="utf-8")
            if ref is None
            else git("show", f"{ref}:{path}")
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    return parse_version(text, path)


def package_version() -> tuple[int, int, int]:
    text = (ROOT / "src" / "tokenops" / "_version.py").read_text(encoding="utf-8")
    match = re.search(r'__version__ = "(\d+)\.(\d+)\.(\d+)"', text)
    if not match:
        sys.exit("check-plugin-versions: cannot read __version__ from src/tokenops/_version.py")
    return int(match[1]), int(match[2]), int(match[3])


def last_tag(before: tuple[int, int, int]) -> tuple[str, tuple[int, int, int]] | None:
    """The highest release tag at or below ``before``."""
    tags = []
    for line in git("tag", "--list", "v*").split():
        match = TAG.match(line)
        if match:
            ver = (int(match[1]), int(match[2]), int(match[3]))
            if ver <= before:
                tags.append((ver, line))
    if not tags:
        return None
    ver, tag = max(tags)
    return tag, ver


def changed(base: str, folder: str) -> bool:
    """True when any file in ``folder`` differs from ``base`` (committed or not)."""
    return bool(git("diff", "--name-only", base, "--", folder).strip())


def check(base: str) -> list[str]:
    problems = []
    for plugin, files in PLUGINS.items():
        folder = f"integrations/{plugin}"
        now = {f: version_at(None, f"{folder}/{f}") for f in files}
        if len(set(now.values())) > 1:
            listed = ", ".join(f"{f} {v}" for f, v in now.items())
            problems.append(f"{plugin}: its version files disagree ({listed})")
            continue
        current = next(iter(now.values()))
        before = version_at(base, f"{folder}/{files[0]}")
        if before is None:
            print(f"  {plugin:12} {current}  new since {base}")
            continue
        if not changed(base, folder):
            print(f"  {plugin:12} {current}  unchanged since {base}")
        elif current == before:
            problems.append(
                f"{plugin}: files changed since {base} but its version is still {current}"
            )
        else:
            print(f"  {plugin:12} {before} -> {current}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", help="release tag to compare with (default: the last one)")
    parser.add_argument(
        "--strict", action="store_true", help="check even when no release is being prepared"
    )
    args = parser.parse_args(argv)

    version = package_version()
    if args.base:
        base, releasing = args.base, True
    else:
        found = last_tag(version)
        if found is None:
            print("check-plugin-versions: no release tag found (run `git fetch --tags`); skipped")
            return 0
        base, tag_version = found
        releasing = tag_version < version
    pretty = ".".join(map(str, version))
    print(f"Plugins since {base} (package {pretty}):")
    problems = check(base)
    if not problems:
        print("ok")
        return 0
    for line in problems:
        print(f"::error::{line}" if releasing or args.strict else f"  note: {line}")
    if releasing or args.strict:
        print("Bump each plugin's version (every file listed in scripts/check-plugin-versions.py).")
        return 1
    print(f"Not a release ({pretty} is already tagged): bump these in the release PR.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
