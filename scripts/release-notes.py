#!/usr/bin/env python3
"""Print the release note for one version: its section of CHANGELOG.md.

Usage: python scripts/release-notes.py X.Y.Z

Fails when the section is missing or empty, so no release goes out without a note.
GitHub shows every line break of a release body and does not resolve relative links
there, so wrapped lines are joined and repo links point at the release tag.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def release_note(changelog: str, version: str) -> str:
    section = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S
    )
    if section is None or not section[1].strip():
        raise SystemExit(f"CHANGELOG.md has no release note for {version}: add a section for it.")
    lines: list[str] = []
    for line in section[1].strip().splitlines():
        text = line.strip()
        starts_block = not text or re.match(r"([-*#>|]|\d+\. |\[[^\]]+\]: )", text)
        if starts_block or not lines or not lines[-1] or lines[-1].startswith("#"):
            lines.append(line.rstrip())
        else:
            lines[-1] += f" {text}"
    link = rf"](https://github.com/theagentplane/tokenops/blob/v{version}/"
    return re.sub(r"\]\((?!https?:|#|mailto:)(?:\./)?", lambda _: link, "\n".join(lines)) + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    print(release_note(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1].lstrip("v")), end="")
