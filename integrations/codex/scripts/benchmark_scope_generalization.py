"""Synthetic held-out structural stress test for scope-aware retrieval.

This intentionally uses generated fixtures, not production-repository tasks. It tests
flat-package retrieval and exact cross-package recovery with 30 sibling packages.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from tokenops_codex import code_context  # noqa: E402

FLAT_CASES = [
    ("encode cobalt ticket", "encode_cobalt_ticket"),
    ("validate amber session", "validate_amber_session"),
    ("rotate indigo lease", "rotate_indigo_lease"),
    ("compress silver payload", "compress_silver_payload"),
    ("reconcile coral account", "reconcile_coral_account"),
]
MONOREPO_CASES = [
    ("reconcile violet account", "reconcile_violet_account"),
    ("reconcile amber account", "reconcile_amber_account"),
    ("reconcile cobalt account", "reconcile_cobalt_account"),
    ("reconcile coral account", "reconcile_coral_account"),
    ("reconcile indigo account", "reconcile_indigo_account"),
    ("reconcile ivory account", "reconcile_ivory_account"),
    ("reconcile jade account", "reconcile_jade_account"),
    ("reconcile lilac account", "reconcile_lilac_account"),
    ("reconcile ochre account", "reconcile_ochre_account"),
    ("reconcile umber account", "reconcile_umber_account"),
]


def _evaluate(cases: list[tuple[str, str]], targets: dict[str, str]) -> list[dict]:
    rows = []
    for query, symbol in cases:
        started = time.perf_counter()
        result = code_context.extract(query, ".", 1200, "auto")
        elapsed_ms = (time.perf_counter() - started) * 1000
        target_path = targets[symbol]
        matches = [
            item for item in result["symbols"]
            if item["path"] == target_path and item["name"] == symbol
        ]
        rank = (
            next(
                index + 1
                for index, item in enumerate(result["symbols"])
                if item["path"] == target_path and item["name"] == symbol
            )
            if matches
            else None
        )
        rows.append(
            {
                "query": query,
                "target": f"{target_path}:{symbol}",
                "rank": rank,
                "scope_fallback": result["scope_fallback"],
                "scope_relation": matches[0]["scope_relation"] if matches else None,
                "elapsed_ms": round(elapsed_ms, 3),
            }
        )
    return rows


def run() -> dict:
    with tempfile.TemporaryDirectory(prefix="tokenops-scope-flat-") as temp:
        root = Path(temp)
        targets = {}
        for index, (_, symbol) in enumerate(FLAT_CASES):
            path = root / f"module_{index}.py"
            path.write_text(f"def {symbol}():\n    return True\n", encoding="utf-8")
            targets[symbol] = path.name
        previous = Path.cwd()
        try:
            os.chdir(root)
            flat_rows = _evaluate(FLAT_CASES, targets)
        finally:
            os.chdir(previous)

    with tempfile.TemporaryDirectory(prefix="tokenops-scope-monorepo-") as temp:
        root = Path(temp)
        targets = {}
        shared_body = "\n".join(
            f"    # {query}\n    value_{index} = None"
            for index, (query, _) in enumerate(MONOREPO_CASES)
        )
        for package_index in range(30):
            package = root / f"package_{package_index:02d}"
            package.mkdir()
            definitions = [
                f"def decoy_{index}():\n{shared_body}\n    return None"
                for index in range(len(MONOREPO_CASES))
            ]
            if package_index >= 20:
                query, symbol = MONOREPO_CASES[package_index - 20]
                definitions.append(f"def {symbol}():\n    return '{query}'")
                targets[symbol] = f"{package.name}/module.py"
            (package / "module.py").write_text("\n\n".join(definitions), encoding="utf-8")
        previous = Path.cwd()
        try:
            os.chdir(root)
            monorepo_rows = _evaluate(MONOREPO_CASES, targets)
        finally:
            os.chdir(previous)

    def summarize(rows: list[dict]) -> dict:
        return {
            "cases": len(rows),
            "top1_recall": round(sum(row["rank"] == 1 for row in rows) / len(rows), 3),
            "top5_recall": round(
                sum(row["rank"] is not None and row["rank"] <= 5 for row in rows) / len(rows),
                3,
            ),
            "fallback_count": sum(row["scope_fallback"] for row in rows),
            "median_local_ms": round(statistics.median(row["elapsed_ms"] for row in rows), 3),
        }

    rows = flat_rows + monorepo_rows
    return {
        "benchmark": "scope-generalization-synthetic-stress",
        "cases": len(rows),
        "layouts": {"flat_package": len(flat_rows), "30_sibling_packages": len(monorepo_rows)},
        "limitations": [
            "generated fixtures, not an independent production repository",
            "retrieval rank is not task completion or billed-token savings",
        ],
        "summary": {
            "flat_package": summarize(flat_rows),
            "30_sibling_packages": summarize(monorepo_rows),
            "combined": summarize(rows),
            "cross_package_target_recovery": sum(
                row["scope_relation"] == "cross-package" for row in monorepo_rows
            ),
        },
        "results": rows,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
