"""Build bounded code maps and expand hash-checked source references locally."""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".rb",
    ".php",
    ".cs",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".hpp",
}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    "coverage",
    "__pycache__",
    ".next",
    ".turbo",
    "uv-cache",
}
SYMBOL = re.compile(
    r"^\s*(?:(?:export|default|async|pub|public|private|protected|static|final|const)\s+)*"
    r"(?:function\s+|class\s+|interface\s+|type\s+|enum\s+|struct\s+|trait\s+|"
    r"fn\s+|func\s+(?:\([^)]*\)\s*)?|def\s+|module\s+)([A-Za-z_$][\w$]*)"
)
MAX_FILES = 2000
MAX_DIRS = 10_000
MAX_SCAN_BYTES = 25_000_000
MAX_FILE_BYTES = 256_000
MAX_SLICE_LINES = 80
DEFAULT_SLICE_LINES = 80
MAX_SLICE_CHARS = 20_000
MAX_ANCHOR_CHARS = 2_000
TEST_PATH_PENALTY = 100


def _terms(value: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value.replace("_", " "))
    tokens = re.findall(r"[a-z0-9]+", spaced.lower())
    normalized = set()
    for term in tokens:
        if term.endswith("ization") and len(term) > 9:
            term = term[:-7] + "ize"
        elif term.endswith("ation") and len(term) > 7:
            term = term[:-5] + "ate"
        elif term.endswith("ing") and len(term) > 5:
            term = term[:-3]
            if len(term) > 2 and term[-1] == term[-2]:
                term = term[:-1]
            if term.endswith(("at", "iz")):
                term += "e"
        elif term.endswith("ed") and len(term) > 4:
            term = term[:-2]
            if term.endswith(("at", "iz")):
                term += "e"
        elif term.endswith("ies") and len(term) > 4:
            term = term[:-3] + "y"
        elif term.endswith("sses"):
            term = term[:-2]
        elif term.endswith(("ches", "shes", "xes")):
            term = term[:-2]
        elif term.endswith("s") and len(term) > 3 and not term.endswith(("ss", "us", "is")):
            term = term[:-1]
        normalized.add(term)
    return normalized


def _is_test_path(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1].lower() if parts else ""
    return (
        any(part.lower() in {"test", "tests", "__tests__", "spec", "specs"} for part in parts)
        or name.startswith("test_")
        or name.endswith(("_test.py", ".spec.ts", ".spec.tsx", ".test.ts", ".test.tsx"))
    )


def status() -> str:
    """Report the built-in adapter availability."""
    return "available (built-in, local, read-only)"


def _root(repo_path: str) -> Path:
    if not isinstance(repo_path, str):
        raise ValueError("repo_path must be a string")
    workspace = Path.cwd().resolve(strict=True)
    supplied = Path(repo_path).expanduser()
    root = (
        supplied.resolve(strict=True)
        if supplied.is_absolute()
        else (workspace / supplied).resolve(strict=True)
    )
    if not root.is_relative_to(workspace):
        raise ValueError("repo_path must stay inside the current workspace")
    if not root.is_dir():
        raise ValueError("repo_path must be a directory")
    return root


def _files(root: Path) -> tuple[list[Path], bool]:
    files = []
    count = 0
    scanned_bytes = 0
    scanned_dirs = 0
    for current, dirs, names in os.walk(root, followlinks=False):
        scanned_dirs += 1
        if scanned_dirs > MAX_DIRS:
            return files, True
        dirs[:] = sorted(
            name
            for name in dirs
            if name.lower() not in SKIP_DIRS and not (Path(current) / name).is_symlink()
        )
        for name in sorted(names):
            path = Path(current) / name
            if path.suffix.lower() not in EXTENSIONS or path.is_symlink():
                continue
            try:
                size = path.stat().st_size
                if size > MAX_FILE_BYTES:
                    continue
                count += 1
                scanned_bytes += size
                if count > MAX_FILES or scanned_bytes > MAX_SCAN_BYTES:
                    return files, True
                files.append(path)
            except OSError:
                continue
    return files, False


def _symbols(path: Path, source: str) -> list[dict[str, Any]]:
    """Extract Python declaration ranges; use stable declaration-line anchors elsewhere."""
    lines = source.splitlines()
    found: list[dict[str, Any]] = []
    if path.suffix.lower() == ".py":
        try:
            tree = ast.parse(source)
        except (SyntaxError, RecursionError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
                end = node.end_lineno or node.lineno
                found.append(
                    {
                        "name": node.name,
                        "line": start,
                        "end_line": end,
                        "signature": " ".join(
                            " ".join(
                                lines[node.lineno - 1 : max(node.body[0].lineno - 1, node.lineno)]
                            )
                            .strip()
                            .split()
                        )[:240],
                        # Body terms make conceptual queries less dependent on symbol names.
                        # Keep their ranking weight low to avoid overwhelming exact names.
                        "body_terms": _terms(" ".join(lines[start - 1 : end])[:4000]),
                    }
                )
            return found
    for index, line in enumerate(lines):
        arrow = re.match(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
            r"(?:async\s*)?(?:function|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)",
            line,
        )
        if arrow:
            found.append(
                {
                    "name": arrow.group(1),
                    "line": index + 1,
                    "end_line": index + 1,
                    "signature": " ".join(line.strip().split())[:240],
                    "body_terms": set(),
                }
            )
            continue
        match = SYMBOL.match(line)
        if match:
            found.append(
                {
                    "name": match.group(1),
                    "line": index + 1,
                    "end_line": index + 1,
                    "signature": " ".join(line.strip().split())[:240],
                    "body_terms": set(),
                }
            )
    return found


def _ref(path: str, start: int, end: int, digest: str) -> str:
    raw = json.dumps([path, start, end, digest], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _python_anchors(path: Path, source: str, start: int) -> list[dict[str, Any]]:
    """Return bounded file/class context for the first page of a Python expansion."""
    if path.suffix.lower() != ".py":
        return []
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError):
        return []

    anchors: list[dict[str, Any]] = []

    def add(kind: str, line: int, value: str, limit: int) -> None:
        text = " ".join(value.strip().split())[:limit]
        current = sum(len(item["source"]) for item in anchors)
        if text and len(anchors) < 20 and current + len(text) <= MAX_ANCHOR_CHARS:
            anchors.append({"kind": kind, "line": line, "source": text})

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            add("module_import", node.lineno, lines[node.lineno - 1], 240)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.lineno < start:
            names = (
                [target.id for target in node.targets if isinstance(target, ast.Name)]
                if isinstance(node, ast.Assign)
                else ([node.target.id] if isinstance(node.target, ast.Name) else [])
            )
            if (
                names
                and all(name.isupper() for name in names)
                and sum(a["kind"] == "module_constant" for a in anchors) < 8
            ):
                add("module_constant", node.lineno, lines[node.lineno - 1], 240)

    classes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and node.lineno < start <= (node.end_lineno or node.lineno)
    ]
    if classes:
        cls = max(classes, key=lambda node: node.lineno)
        text = "\n".join(lines[cls.lineno - 1 : min(cls.body[0].lineno, cls.lineno + 4) - 1])
        add("enclosing_class", cls.lineno, text, 400)
    return anchors


def _unref(ref_id: str) -> tuple[str, int, int, str]:
    if not isinstance(ref_id, str) or not ref_id:
        raise ValueError("invalid source reference")
    if len(ref_id) > 4096:
        raise ValueError("ref_id is too long")
    try:
        raw = base64.urlsafe_b64decode(ref_id + "=" * (-len(ref_id) % 4))
        value = json.loads(raw)
        path, start, end, digest = value
        if (
            not isinstance(path, str)
            or Path(path).is_absolute()
            or ".." in Path(path).parts
            or not isinstance(start, int)
            or isinstance(start, bool)
            or start < 1
            or not isinstance(end, int)
            or isinstance(end, bool)
            or end < start
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise ValueError
        return path, start, end, digest
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("invalid source reference") from error


def extract(query: str, repo_path: str = ".", budget: int = 800) -> dict[str, Any]:
    """Return a task-ranked declaration map with compact, verifiable source references."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be empty")
    if len(query) > 500:
        raise ValueError("query must be at most 500 characters")
    if not isinstance(budget, int) or isinstance(budget, bool) or not 100 <= budget <= 5000:
        raise ValueError("budget must be between 100 and 5000 tokens")
    if len(json.dumps([query], separators=(",", ":"))) + 128 > budget * 4:
        raise ValueError("budget is too small for this query; increase the budget")
    root = _root(repo_path)
    terms = _terms(query)
    if not terms:
        raise ValueError("query must contain at least one searchable word")
    asks_for_tests = bool(terms & {"test", "tests", "pytest", "fixture", "spec", "specs"})
    candidates = []
    document_count = 0
    document_frequency = {term: 0 for term in terms}
    paths, scan_limited = _files(root)
    for path in paths:
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        relative = path.relative_to(root).as_posix()
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        path_terms = _terms(relative)
        for symbol in _symbols(path, source):
            symbol_terms = _terms(symbol["name"])
            signature_terms = _terms(symbol["signature"])
            name_hits = terms & symbol_terms
            path_hits = terms & path_terms
            signature_hits = terms & signature_terms
            body_hits = terms & symbol.get("body_terms", set())
            document_terms = name_hits | path_hits | signature_hits | body_hits
            document_count += 1
            for term in document_terms:
                document_frequency[term] += 1
            if not document_terms:
                continue
            # Test names often repeat implementation vocabulary and can crowd out
            # the production symbol. Keep them searchable, but only lead with them
            # when the task explicitly asks about tests or fixtures.
            candidates.append(
                (
                    relative,
                    symbol,
                    digest,
                    name_hits,
                    path_hits,
                    signature_hits,
                    body_hits,
                )
            )

    def idf(term: str) -> float:
        frequency = document_frequency[term]
        return math.log(1 + (document_count - frequency + 0.5) / (frequency + 0.5))

    ranked = []
    for relative, symbol, digest, name_hits, path_hits, signature_hits, body_hits in candidates:
        score = (
            8 * sum(idf(term) for term in name_hits)
            + 3 * sum(idf(term) for term in path_hits)
            + 4 * sum(idf(term) for term in signature_hits)
            + sum(idf(term) for term in body_hits)
        )
        if _is_test_path(relative) and not asks_for_tests:
            score -= TEST_PATH_PENALTY
        if score > 0:
            ranked.append((score, relative, symbol, digest))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]["line"]))

    cap_chars = budget * 4
    entries = []
    for score, relative, symbol, digest in ranked:
        if len(entries) >= 40:
            break
        entry = {
            "name": symbol["name"],
            "path": relative,
            "line": symbol["line"],
            "end_line": symbol["end_line"],
            "score": score,
            "signature": symbol["signature"],
            "ref_id": _ref(relative, symbol["line"], symbol["end_line"], digest),
        }
        if len(json.dumps([query, *entries, entry], separators=(",", ":"))) + 128 > cap_chars:
            continue
        entries.append(entry)
    approximate_chars = len(json.dumps([query, *entries], separators=(",", ":"))) + 128
    return {
        "engine": "tokenops-semantic-zoom",
        "query": query,
        "budget": budget,
        "approx_context_tokens": (approximate_chars + 3) // 4,
        "scan_limited": scan_limited,
        "results_truncated": len(ranked) > len(entries),
        "symbols": entries,
    }


def expand(
    ref_id: str,
    repo_path: str = ".",
    offset: int = 0,
    line_count: int = DEFAULT_SLICE_LINES,
) -> dict[str, Any]:
    """Expand an exact source reference, rejecting stale, escaped, or oversized requests."""
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if (
        not isinstance(line_count, int)
        or isinstance(line_count, bool)
        or not 1 <= line_count <= MAX_SLICE_LINES
    ):
        raise ValueError(f"line_count must be between 1 and {MAX_SLICE_LINES}")
    root = _root(repo_path)
    relative, start, end, expected_hash = _unref(ref_id)
    candidate = root / relative
    current = candidate
    while current != root:
        if current.is_symlink():
            raise ValueError("source reference points through a symbolic link")
        current = current.parent
    if candidate.is_symlink():
        raise ValueError("source reference points to a symbolic link")
    try:
        path = candidate.resolve(strict=True)
    except FileNotFoundError as error:
        raise ValueError(
            f"source reference is missing for {relative}:{start}; rerun code_context for this "
            "file or symbol, then expand the new reference. Do not guess line numbers."
        ) from error
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("source reference is outside the workspace or is not a regular file")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("source file exceeds the 256 KB safety limit")
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ValueError("source file is unavailable or is not UTF-8") from error
    if hashlib.sha256(source.encode("utf-8")).hexdigest() != expected_hash:
        raise ValueError(
            f"content hash mismatch for {relative}:{start}-{end}; rerun code_context for this "
            "file or symbol, then expand the new reference. Do not guess line numbers or read the "
            "whole file as a fallback."
        )
    lines = source.splitlines()
    end = min(end, len(lines))
    if start > len(lines):
        raise ValueError("source reference line no longer exists")
    first = start + offset
    if first > end:
        raise ValueError("offset is past the end of this source reference")
    last = min(end, first + line_count - 1)
    selected = lines[first - 1 : last]
    while selected and sum(len(line) + 1 for line in selected) > MAX_SLICE_CHARS:
        selected.pop()
    if not selected:
        raise ValueError("source line exceeds the 20 KB safety limit")
    actual_last = first + len(selected) - 1
    anchors = _python_anchors(path, source, start) if offset == 0 else []
    return {
        "path": relative,
        "start_line": first,
        "end_line": actual_last,
        "source": "\n".join(selected),
        "anchors": anchors,
        "complete": actual_last >= end,
        "next_offset": actual_last - start + 1,
        "sha256": expected_hash,
    }
