import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release-notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

## [Unreleased]

## [1.1.0] - 2026-12-30

Compatible: one
sentence.

### Added

- A [guide](docs/savers.md): what
  it does.
  - Nested
    item.

## [1.0.0] - 2026-12-01

- Old.
"""


def test_note_is_the_versions_section_with_joined_lines_and_full_links():
    assert release_notes.release_note(CHANGELOG, "1.1.0") == (
        "Compatible: one sentence.\n\n### Added\n\n"
        "- A [guide](https://github.com/theagentplane/tokenops/blob/v1.1.0/docs/savers.md):"
        " what it does.\n  - Nested item.\n"
    )


@pytest.mark.parametrize("version", ["1.2.0", "1.1", "Unreleased"])
def test_missing_or_empty_section_fails(version):
    with pytest.raises(SystemExit, match="no release note"):
        release_notes.release_note(CHANGELOG, version)
