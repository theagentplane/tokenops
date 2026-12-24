#!/usr/bin/env python3
"""Pack each agent plugin into the folder shape its official catalog accepts.

The plugins live in ``integrations/<agent>``, but some catalogs cannot take a subfolder of this repo:

* **Claude Code**: the directory refuses a repo whose top ``.gitattributes`` uses Git LFS, and refuses
  shell variables in the hook commands of a plugin that sits in a subfolder. The bundle is the plugin
  at the top of its own tree, to publish as a branch.
* **Gemini CLI**: the gallery wants ``gemini-extension.json`` at the top of the repo or of the release
  archive. The bundle is that archive.
* **Codex**: OpenAI's directory does not take hooks. The bundle leaves out the hooks and the skills
  that need them, and its README and report do not offer them, so it is the doctor only.

Only files that git tracks are packed, and every bundle carries the repo's license. Nothing is
published: this writes to ``--out`` (default ``build/listings``) and stops.

    python scripts/build-listing-bundles.py              # all bundles
    python scripts/build-listing-bundles.py claude-code  # one
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tarfile
import zipfile
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parent.parent

#: A fixed time for archive entries, so the same commit always gives the same archive.
EPOCH = (2020, 1, 1, 0, 0, 0)


@dataclass(frozen=True)
class Bundle:
    manifest: str
    #: Folders and files of the plugin that the catalog does not take.
    leave_out: tuple[str, ...] = ()
    #: "zip", "tar.gz" or None for a plain folder.
    archive: str | None = None


BUNDLES: dict[str, Bundle] = {
    "claude-code": Bundle(".claude-plugin/plugin.json"),
    "gemini-cli": Bundle("gemini-extension.json", archive="tar.gz"),
    "codex": Bundle(
        ".codex-plugin/plugin.json",
        leave_out=("hooks", "skills/saver", "skills/saver-eval", "skills/send-diagnostics"),
        archive="zip",
    ),
}

#: The Codex listing text without the saver mode that the bundle does not have.
CODEX_INTERFACE = {
    "longDescription": "Reads your Codex session logs on your machine: the prompts that cost the "
    "most, why, and what to change. Nothing leaves your machine.",
    "defaultPrompt": ["Why am I hitting my Codex limit?"],
}

#: Edits that stop the Codex report from offering saver mode: (file, text, replacement).
CODEX_EDITS = (
    (
        "scripts/tokenops_codex/__init__.py",
        """    install=(
        "  Warn me before the next one, in Codex:",
        "    codex plugin marketplace add theagentplane/tokenops, then $tokenops:saver on",
    ),
""",
        "",
    ),
    ("scripts/tokenops_codex/__init__.py", '    mcp_switch="codex",\n', ""),
    (
        "scripts/tokenops_cli.py",
        "        hooks_note=hooks.silent_note,\n",
        "        hooks_note=hooks.silent_note,\n        in_plugin=False,\n",
    ),
)


def tracked(folder: pathlib.Path) -> list[pathlib.PurePosixPath]:
    """The files git tracks in ``folder``, relative to it."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "."], cwd=folder, check=True, capture_output=True, text=True
    ).stdout
    return [pathlib.PurePosixPath(name) for name in out.split("\0") if name]


def is_left_out(path: pathlib.PurePosixPath, leave_out: tuple[str, ...]) -> bool:
    return any(path == pathlib.PurePosixPath(p) or path.is_relative_to(p) for p in leave_out)


def without_saver(folder: pathlib.Path, root: pathlib.Path) -> None:
    """Make the packed Codex README and report match a plugin without saver mode."""
    shutil.copy2(root / "scripts" / "listings" / "codex-README.md", folder / "README.md")
    for name, old, new in CODEX_EDITS:
        text = (folder / name).read_text(encoding="utf-8")
        if text.count(old) != 1:
            sys.exit(f"build-listing-bundles: {name} changed; update CODEX_EDITS")
        (folder / name).write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def build(agent: str, out: pathlib.Path, root: pathlib.Path = ROOT) -> pathlib.Path:
    """Write the bundle for ``agent`` under ``out``; return the folder or archive to submit."""
    bundle = BUNDLES[agent]
    source = root / "integrations" / agent
    target = out / agent
    if target.exists():
        shutil.rmtree(target)
    for rel in tracked(source):
        if is_left_out(rel, bundle.leave_out):
            continue
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, target / rel)
    if not (target / "LICENSE").exists():
        shutil.copy2(root / "LICENSE.txt", target / "LICENSE")

    manifest_path = target / bundle.manifest
    if not manifest_path.is_file():
        sys.exit(f"build-listing-bundles: {agent} has no {bundle.manifest}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if agent == "codex":
        without_saver(target, root)
        manifest["interface"].update(CODEX_INTERFACE)
        text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        manifest_path.write_text(text, encoding="utf-8", newline="\n")
    if bundle.archive is None:
        return target
    return pack(target, out / f"tokenops-{agent}-{manifest['version']}.{bundle.archive}")


def pack(folder: pathlib.Path, archive: pathlib.Path) -> pathlib.Path:
    """Pack ``folder`` with its files at the top of the archive."""
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
            for path in files:
                info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), EPOCH)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (path.stat().st_mode & 0o777) << 16
                zipped.writestr(info, path.read_bytes())
    else:
        with tarfile.open(archive, "w:gz") as tar:
            for path in files:
                tar.add(path, path.relative_to(folder).as_posix())
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("agents", nargs="*", metavar="agent", help=", ".join(BUNDLES))
    parser.add_argument("--out", type=pathlib.Path, default=ROOT / "build" / "listings")
    args = parser.parse_args(argv)
    unknown = sorted(set(args.agents) - set(BUNDLES))
    if unknown:
        parser.error(f"no bundle for {', '.join(unknown)}; pick from {', '.join(BUNDLES)}")
    args.out.mkdir(parents=True, exist_ok=True)
    for agent in args.agents or BUNDLES:
        print(f"{agent}: {build(agent, args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
