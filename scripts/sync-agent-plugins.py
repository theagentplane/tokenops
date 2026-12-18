#!/usr/bin/env python3
"""Write the shared doctor core's price file, then copy the core into every agent plugin.

The plugins run without the ``agent-tokenops`` package installed, so they cannot import
``tokenops.framework.pricing``. Their prices are generated from it instead, so the repository
keeps one price source (ADR 0009). An agent installs only its plugin's own folder, so each plugin
carries a generated copy of ``integrations/core/tokenops_core`` (ADR 0013), and of the SDK's
policy engine, ``src/tokenops/framework``, as ``tokenops_engine`` (ADR 0017): the same policies
the SDK runs, standard library only, with Chronicle's ``AbortCall`` replaced by a local class.

Run ``python scripts/sync-agent-plugins.py`` after changing ``DEFAULT_RATES`` or the core;
``tests/claude_code`` fails while a copy is stale. ``--check`` only reports stale files.
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
CORE = ROOT / "integrations" / "core" / "tokenops_core"
TARGET = CORE / "prices.json"
PLUGINS = (
    "claude-code",
    "codex",
    "gemini-cli",
    "antigravity",
    "opencode",
    "copilot-cli",
    "qwen-code",
    "pi",
    "cursor",
)
FRAMEWORK = ROOT / "src" / "tokenops" / "framework"
#: Framework modules the engine copy leaves out: they need Chronicle or the SDK's package.
ENGINE_SKIP = {"__init__.py", "boundary.py"}
ENGINE_INIT = (
    '"""TokenOps\' policy engine, generated from ``src/tokenops/framework`` by\n'
    "scripts/sync-agent-plugins.py. Do not edit: change the framework and run the script.\n"
    '"""\n'
)
ABORT_SHIM = (
    "class AbortCall(Exception):  # noqa: N818 - Chronicle's name\n"
    '    """Stand-in for ``chronicle.AbortCall``: the plugins run without Chronicle."""\n'
)


def rendered() -> str:
    from tokenops.framework.pricing import (
        CACHE_WRITE_1H,
        CACHE_WRITE_5M,
        DEFAULT_RATES,
        PRICES_AS_OF,
    )

    models = {
        name: {
            "input": r.input / 1e6,
            "output": r.output / 1e6,
            "cache_read": (r.cached if r.cached is not None else r.input // 2) / 1e6,
        }
        for name, r in sorted(DEFAULT_RATES.items())
        if not name.startswith("gpt-4o")  # approximate rows, not used by a coding agent
    }
    data = {
        "_generated": "by scripts/sync-agent-plugins.py from tokenops.framework.pricing; USD per 1M tokens",
        "as_of": PRICES_AS_OF,
        "cache_write_5m": CACHE_WRITE_5M,
        "cache_write_1h": CACHE_WRITE_1H,
        "models": models,
    }
    return json.dumps(data, indent=1) + "\n"


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def core_files() -> dict[str, bytes]:
    """The core's files by name, prices included (as they will be after a sync)."""
    files = {
        p.name: _lf(p.read_bytes())
        for p in sorted(CORE.iterdir())
        if p.is_file() and p.suffix in (".py", ".json")
    }
    files["prices.json"] = rendered().encode("utf-8")
    return files


def engine_files() -> dict[str, bytes]:
    """The SDK framework as the plugins' ``tokenops_engine`` package, by relative path."""
    files = {"__init__.py": ENGINE_INIT.encode("utf-8")}
    for p in sorted(FRAMEWORK.rglob("*.py")):
        rel = p.relative_to(FRAMEWORK).as_posix()
        if rel in ENGINE_SKIP or "__pycache__" in rel:
            continue
        text = _lf(p.read_bytes()).decode("utf-8")
        text = text.replace("from chronicle import AbortCall\n", ABORT_SHIM)
        text = text.replace("tokenops.framework", "tokenops_engine")
        files[rel] = text.encode("utf-8")
    return files


def engines() -> list[pathlib.Path]:
    return [folder.parent / "tokenops_engine" for folder in copies()]


def _tree(folder: pathlib.Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): _lf(p.read_bytes())
        for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def copies() -> list[pathlib.Path]:
    return [
        ROOT / "integrations" / name / "scripts" / "tokenops_core"
        for name in PLUGINS
        if (ROOT / "integrations" / name / "scripts").is_dir()
    ]


def stale() -> list[str]:
    """Files that differ from what a sync would write."""
    want = core_files()
    out = []
    if _lf(TARGET.read_bytes()) != want["prices.json"]:
        out.append(str(TARGET.relative_to(ROOT)))
    for folder in copies():
        have = {p.name: _lf(p.read_bytes()) for p in folder.glob("*") if p.is_file()}
        if have != want:
            out.append(str(folder.relative_to(ROOT)))
    engine = engine_files()
    for folder in engines():
        if not folder.is_dir() or _tree(folder) != engine:
            out.append(str(folder.relative_to(ROOT)))
    return out


def sync() -> None:
    TARGET.write_text(rendered(), encoding="utf-8", newline="\n")
    want = core_files()
    for folder in copies():
        folder.mkdir(exist_ok=True)
        for p in folder.glob("*"):
            if p.is_file() and p.name not in want:
                p.unlink()
        for name, data in want.items():
            (folder / name).write_bytes(data)
        print(f"wrote {folder.relative_to(ROOT)}")
    engine = engine_files()
    for folder in engines():
        for rel in _tree(folder) if folder.is_dir() else {}:
            if rel not in engine:
                (folder / rel).unlink()
        for rel, data in engine.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_bytes(data)
        print(f"wrote {folder.relative_to(ROOT)}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        bad = stale()
        print("\n".join(f"stale: {b}" for b in bad) or "in sync")
        sys.exit(1 if bad else 0)
    sync()
