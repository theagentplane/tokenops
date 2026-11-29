"""Build bounded code maps and expand hash-checked source references locally."""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import math
import os
import re
import threading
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
METHOD = re.compile(
    r"^\s*(?:(?:export|default|async|pub|public|private|protected|static|final|const|"
    r"virtual|override|inline|extern|unsafe|synchronized|abstract|open|suspend)\s+)*"
    r"(?:[\w:<>,*&?.\[\]]+\s+)?(~?[A-Za-z_$][\w$]*(?:::[A-Za-z_$][\w$]*)*)\s*\([^;]*\)"
    r"(?:\s*(?:const|noexcept|throws\s+[\w., ]+|->[^{;]+))*\s*\{?\s*$"
)
NON_METHODS = {"if", "for", "while", "switch", "catch", "return", "throw", "new", "assert"}
PACKAGE_MARKERS = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "package.json",
    "cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "gemfile",
    "mix.exs",
    "deno.json",
    "deno.jsonc",
    "cmakelists.txt",
}
MAX_FILES = 2000
MAX_DIRS = 10_000
MAX_SCAN_BYTES = 25_000_000
MAX_FILE_BYTES = 256_000
MAX_SLICE_LINES = 80
DEFAULT_SLICE_LINES = 80
MAX_SLICE_CHARS = 20_000
MAX_ANCHOR_CHARS = 2_000
MAX_INDEX_ROOTS = 3
TEST_PATH_PENALTY = 100
SCOPE_CONFIDENCE_MARGIN = 1.2
SCOPE_NEARBY_RATIO = 0.75
_INDEX_CACHE: dict[Path, dict[Path, dict[str, Any]]] = {}
_INDEX_LOCK = threading.RLock()


def _invalidate_index(root: Path) -> None:
    with _INDEX_LOCK:
        _INDEX_CACHE.pop(root, None)


def _terms(value: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value.replace("_", " "))
    tokens = re.findall(r"[a-z0-9]+", spaced.lower())
    return {_normalize_term(term) for term in tokens}


def _normalize_term(term: str) -> str:
    if term.endswith("ization") and len(term) > 9:
        return term[:-7] + "ize"
    if term.endswith("ation") and len(term) > 7:
        return term[:-5] + "ate"
    if term.endswith("ing") and len(term) > 5:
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
    return term


def _source_hits(source: str, query_terms: set[str]) -> set[str]:
    """Find likely query terms with one regex scan instead of tokenizing whole files."""
    variant_terms: dict[str, set[str]] = {}
    for term in query_terms:
        stem = term[:-1] if term.endswith("e") else term
        for variant in {
            term,
            stem,
            term + "s",
            term + "ed",
            term + "ing",
            stem + "ed",
            stem + "ing",
        }:
            if variant:
                variant_terms.setdefault(variant, set()).add(term)
    alternatives = "|".join(
        re.escape(variant) for variant in sorted(variant_terms, key=len, reverse=True)
    )
    pattern = re.compile(
        rf"(?<![A-Za-z0-9])(?:{alternatives})(?![A-Za-z0-9])", re.IGNORECASE
    )
    hits = set()
    for match in pattern.finditer(source):
        hits.update(variant_terms.get(match.group().lower(), set()))
    return hits


def _is_test_path(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1].lower() if parts else ""
    return (
        any(part.lower() in {"test", "tests", "__tests__", "spec", "specs"} for part in parts)
        or name.startswith("test_")
        or name.endswith(("_test.py", ".spec.ts", ".spec.tsx", ".test.ts", ".test.tsx"))
    )


def _package_scope(path: str, package_roots: set[str] | None = None) -> str:
    """Use the nearest package manifest, with a shallow path fallback for source-only repos."""
    directories = Path(path).parts[:-1]
    package_roots = package_roots or set()
    for depth in range(len(directories), -1, -1):
        candidate = "/".join(directories[:depth]) or "."
        if candidate in package_roots:
            return candidate
    return "/".join(directories[:2]) if directories else "."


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


def _files(root: Path) -> tuple[list[Path], bool, set[str]]:
    files = []
    package_roots: set[str] = set()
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
        current_path = Path(current)
        if any(name.lower() in PACKAGE_MARKERS for name in names) or ".codex-plugin" in dirs:
            relative_root = current_path.relative_to(root).as_posix()
            package_roots.add(relative_root if relative_root != "." else ".")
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
                    return files, True, package_roots
                files.append(path)
            except OSError:
                continue
    return files, False, package_roots


def _indexed_sources(root: Path, paths: list[Path]) -> list[dict[str, Any]]:
    """Cache parsed symbols per root and invalidate changed or removed source files."""
    current_paths = set(paths)
    with _INDEX_LOCK:
        cache = _INDEX_CACHE.setdefault(root, {})
        for cached_path in set(cache) - current_paths:
            del cache[cached_path]

        indexed = []
        for path in paths:
            try:
                stat = path.stat()
                signature = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                record = cache.get(path)
                if record is None or record["stat_signature"] != signature:
                    source = path.read_text(encoding="utf-8")
                    record = {
                        "path": path,
                        "relative": path.relative_to(root).as_posix(),
                        "source": source,
                        "digest": hashlib.sha256(source.encode("utf-8")).hexdigest(),
                        "symbols": _symbols(path, source),
                        "stat_signature": signature,
                    }
                    cache[path] = record
                indexed.append(record)
            except (OSError, UnicodeError):
                cache.pop(path, None)

        _INDEX_CACHE.pop(root, None)
        _INDEX_CACHE[root] = cache
        while len(_INDEX_CACHE) > MAX_INDEX_ROOTS:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        return indexed


def _symbols(path: Path, source: str) -> list[dict[str, Any]]:
    """Extract Python AST ranges and brace-balanced ranges for common compiled languages."""
    lines = source.splitlines()
    line_offsets = [0]
    for line in lines:
        line_offsets.append(line_offsets[-1] + len(line) + 1)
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
                        "range_quality": "python_ast",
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
            if path.suffix.lower() in {".py", ".rb"}:
                end_line, range_quality = index + 1, "line"
            else:
                end_line, range_quality = _brace_range(lines, index, source, line_offsets)
            found.append(
                {
                    "name": arrow.group(1),
                    "line": index + 1,
                    "end_line": end_line,
                    "range_quality": range_quality,
                    "signature": " ".join(line.strip().split())[:240],
                    "body_terms": _terms(" ".join(lines[index:end_line])[:4000]),
                }
            )
            continue
        match = SYMBOL.match(line)
        method = None if match else METHOD.match(line)
        if match or (method and method.group(1).split("::")[-1] not in NON_METHODS):
            declaration = match or method
            if path.suffix.lower() in {".py", ".rb"}:
                end_line, range_quality = index + 1, "line"
            else:
                end_line, range_quality = _brace_range(lines, index, source, line_offsets)
            found.append(
                {
                    "name": declaration.group(1).split("::")[-1],
                    "line": index + 1,
                    "end_line": end_line,
                    "range_quality": range_quality,
                    "signature": " ".join(line.strip().split())[:240],
                    "body_terms": _terms(" ".join(lines[index:end_line])[:4000]),
                }
            )
    return found


def _brace_range(
    lines: list[str],
    start_index: int,
    source: str | None = None,
    line_offsets: list[int] | None = None,
) -> tuple[int, str]:
    """Find a declaration's closing brace while ignoring ordinary comments and strings."""
    source = source if source is not None else "\n".join(lines)
    if line_offsets is None:
        line_offsets = [0]
        for line in lines:
            line_offsets.append(line_offsets[-1] + len(line) + 1)
    start_offset = line_offsets[start_index]
    state = "code"
    quote = ""
    escaped = False
    depth = 0
    paren_depth = 0
    signature_type_depth = 0
    opened = False
    line_number = start_index + 1
    start_indent = len(lines[start_index]) - len(lines[start_index].lstrip())
    header_line_count = 0
    index = start_offset
    while index < len(source):
        char = source[index]
        next_char = source[index + 1] if index + 1 < len(source) else ""
        if char == "\n":
            line_number += 1
            if not opened:
                header_line_count += 1
                current_line = lines[line_number - 2].strip()
                next_line = lines[line_number - 1] if line_number <= len(lines) else ""
                next_text = next_line.strip()
                next_indent = len(next_line) - len(next_line.lstrip())
                if current_line.endswith(";") or header_line_count > 20:
                    return start_index + 1, "line"
                if (
                    next_text
                    and not next_text.startswith(("{", "//", "/*", "*"))
                    and next_indent <= start_indent
                    and not next_text.startswith((":", "->", "where", "throws"))
                    and not current_line.endswith(("(", ",", ":", "->", "throws"))
                ):
                    return start_index + 1, "line"
            if state == "line_comment":
                state = "code"
            index += 1
            continue
        if state == "line_comment":
            index += 1
            continue
        if state == "block_comment":
            if char == "*" and next_char == "/":
                state = "code"
                index += 2
            else:
                index += 1
            continue
        if state == "string":
            if quote == '"""' and source.startswith('"""', index):
                state = "code"
                index += 3
                continue
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                state = "code"
            index += 1
            continue
        if char == "/" and next_char == "/":
            state = "line_comment"
            index += 2
            continue
        if char == "/" and next_char == "*":
            state = "block_comment"
            index += 2
            continue
        if char in {'"', "'", "`"}:
            # Rust/C++ raw strings and C# verbatim strings need grammar-aware parsing.
            prefix = source[max(0, index - 12) : index]
            if char == '"' and (
                source[index - 1 : index] in {"r", "R", "@"}
                or re.search(r"(?:\bR|b?r#{0,10})$", prefix, re.IGNORECASE)
            ):
                return start_index + 1, "line"
            state = "string"
            quote = '"""' if source.startswith('"""', index) else char
            index += len(quote)
            continue
        if char == "(" and not opened:
            paren_depth += 1
        elif char == ")" and not opened and paren_depth:
            paren_depth -= 1
        elif char == "{" and not opened and not signature_type_depth and paren_depth == 0:
            header = source[start_offset:index].rstrip()
            if header.endswith(":") and ")" in header:
                signature_type_depth = 1
            else:
                opened = True
                depth = 1
        elif char == "{" and signature_type_depth:
            signature_type_depth += 1
        elif char == "{" and opened:
            depth += 1
        elif char == "}" and signature_type_depth:
            signature_type_depth -= 1
        elif char == "}" and opened:
            depth -= 1
            if depth == 0:
                return line_number, "brace_balanced"
        index += 1
    return start_index + 1, "line"


def _ref(path: str, start: int, end: int, digest: str, range_quality: str = "line") -> str:
    raw = json.dumps(
        [path, start, end, digest, range_quality], separators=(",", ":")
    ).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _python_anchors(
    path: Path, source: str, start: int, reserved_chars: int = 0
) -> list[dict[str, Any]]:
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
        current = reserved_chars + sum(len(item["source"]) for item in anchors)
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


def _adjacent_comment_anchors(lines: list[str], start: int) -> list[dict[str, Any]]:
    """Preserve directly attached rationale comments without normalizing their text."""
    comments = []
    index = start - 2
    while index >= 0 and len(comments) < 10:
        line = lines[index]
        stripped = line.lstrip()
        if stripped.startswith(("#", "//", "/*", "*", "--")):
            comments.append(line)
            index -= 1
            continue
        break
    comments.reverse()
    text = "\n".join(comments)
    if not text or len(text) > MAX_ANCHOR_CHARS:
        return []
    return [{"kind": "adjacent_comments", "line": start - len(comments), "source": text}]


def _unref(ref_id: str) -> tuple[str, int, int, str, str]:
    if not isinstance(ref_id, str) or not ref_id:
        raise ValueError("invalid source reference")
    if len(ref_id) > 4096:
        raise ValueError("ref_id is too long")
    try:
        raw = base64.urlsafe_b64decode(ref_id + "=" * (-len(ref_id) % 4))
        value = json.loads(raw)
        if not isinstance(value, list) or len(value) not in {4, 5}:
            raise ValueError
        path, start, end, digest = value[:4]
        range_quality = value[4] if len(value) == 5 else "line"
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
            or range_quality not in {"line", "brace_balanced", "python_ast"}
        ):
            raise ValueError
        return path, start, end, digest, range_quality
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("invalid source reference") from error


def extract(
    query: str,
    repo_path: str = ".",
    budget: int = 800,
    scope_mode: str = "auto",
) -> dict[str, Any]:
    """Return a task-ranked declaration map with compact, verifiable source references."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be empty")
    if len(query) > 500:
        raise ValueError("query must be at most 500 characters")
    if not isinstance(budget, int) or isinstance(budget, bool) or not 100 <= budget <= 5000:
        raise ValueError("budget must be between 100 and 5000 tokens")
    if not isinstance(scope_mode, str) or scope_mode not in {"auto", "all"}:
        raise ValueError("scope_mode must be 'auto' or 'all'")
    if len(json.dumps([query], separators=(",", ":"))) + 128 > budget * 4:
        raise ValueError("budget is too small for this query; increase the budget")
    root = _root(repo_path)
    terms = _terms(query)
    if not terms:
        raise ValueError("query must contain at least one searchable word")
    asks_for_tests = bool(terms & {"test", "tests", "pytest", "fixture", "spec", "specs"})
    paths, scan_limited, package_roots = _files(root)
    sources = _indexed_sources(root, paths)
    scope_file_hits: dict[str, list[tuple[set[str], set[str]]]] = {}
    file_frequency = {term: 0 for term in terms}
    for record in sources:
        relative = record["relative"]
        source = record["source"]
        path_terms = _terms(relative)
        content_hits = _source_hits(source, terms)
        for term in content_hits:
            file_frequency[term] += 1
        package_scope = _package_scope(relative, package_roots)
        scope_file_hits.setdefault(package_scope, []).append(
            (terms & path_terms, content_hits)
        )

    def file_idf(term: str) -> float:
        frequency = file_frequency[term]
        return math.log(1 + (len(sources) - frequency + 0.5) / (frequency + 0.5))

    scope_scores: dict[str, float] = {}
    for scope, file_hits in scope_file_hits.items():
        scores = [
            4 * sum(file_idf(term) for term in path_hits)
            + sum(file_idf(term) for term in content_hits)
            for path_hits, content_hits in file_hits
        ]
        if scores and max(scores) > 0:
            ordered = sorted(scores, reverse=True)
            scope_scores[scope] = ordered[0] + 0.25 * sum(ordered[1:3])
    ranked_scopes = sorted(
        ((score, scope) for scope, score in scope_scores.items()),
        key=lambda item: (-item[0], item[1]),
    )
    top_scope_score = ranked_scopes[0][0] if ranked_scopes else 0.0
    runner_up_score = ranked_scopes[1][0] if len(ranked_scopes) > 1 else 0.0
    scope_confident = bool(
        top_scope_score > 0
        and (runner_up_score <= 0 or top_scope_score >= runner_up_score * SCOPE_CONFIDENCE_MARGIN)
    )
    if scope_confident:
        selected_scopes = {
            scope
            for score, scope in ranked_scopes
            if score >= top_scope_score * SCOPE_NEARBY_RATIO
        }
    else:
        selected_scopes = {ranked_scopes[0][1]} if ranked_scopes else set()

    # Stage two ranks declarations with package priority while retaining cross-package hits.
    candidates = []
    document_count = 0
    document_frequency = {term: 0 for term in terms}
    for record in sources:
        path = record["path"]
        relative = record["relative"]
        digest = record["digest"]
        path_terms = _terms(relative)
        for symbol in record["symbols"]:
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

    scored = []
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
            scored.append(
                (score, relative, symbol, digest, name_hits, signature_hits)
            )

    primary_scores = [
        score
        for score, relative, *_ in scored
        if _package_scope(relative, package_roots) in selected_scopes
    ]
    cross_exact_scores = [
        score
        for score, relative, _, _, name_hits, signature_hits in scored
        if _package_scope(relative, package_roots) not in selected_scopes
        and (name_hits or signature_hits)
    ]
    cross_package_scores = [
        score
        for score, relative, *_ in scored
        if _package_scope(relative, package_roots) not in selected_scopes
    ]
    scope_fallback = bool(
        scope_mode == "auto"
        and (
            not primary_scores
            or not scope_confident
            or (
                cross_package_scores
                and max(cross_package_scores) >= max(primary_scores) * 0.75
            )
        )
    )
    cross_package_matches = len(cross_exact_scores)

    ranked = []
    for score, relative, symbol, digest, name_hits, signature_hits in scored:
        in_primary = _package_scope(relative, package_roots) in selected_scopes
        weighted_score = score
        if scope_mode == "auto" and not scope_fallback:
            if in_primary:
                weighted_score *= 1.5
            elif name_hits or signature_hits:
                weighted_score *= 2.0
        ranked.append(
            (
                weighted_score,
                relative,
                symbol,
                digest,
                "primary" if in_primary else "cross-package",
                "exact" if name_hits else ("signature" if signature_hits else "body"),
            )
        )
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]["line"]))

    cap_chars = budget * 4
    scope_summaries = [
        {
            "path": scope,
            "score": round(score, 3),
            "searched": True,
            "priority": scope in selected_scopes,
        }
        for score, scope in ranked_scopes[:10]
    ]
    entries = []
    context = {"query": query, "scopes": scope_summaries, "symbols": entries}
    while len(json.dumps(context, separators=(",", ":"))) + 256 > cap_chars and scope_summaries:
        scope_summaries.pop()
    for score, relative, symbol, digest, scope_relation, match_strength in ranked:
        if len(entries) >= 40:
            break
        entry = {
            "name": symbol["name"],
            "path": relative,
            "package_scope": _package_scope(relative, package_roots),
            "line": symbol["line"],
            "end_line": symbol["end_line"],
            "score": score,
            "scope_relation": scope_relation,
            "match_strength": match_strength,
            "signature": symbol["signature"],
            "range_quality": symbol["range_quality"],
            "ref_id": _ref(
                relative,
                symbol["line"],
                symbol["end_line"],
                digest,
                symbol["range_quality"],
            ),
        }
        context["symbols"] = [*entries, entry]
        if len(json.dumps(context, separators=(",", ":"))) + 256 > cap_chars:
            continue
        entries.append(entry)
    context["symbols"] = entries
    approximate_chars = len(json.dumps(context, separators=(",", ":"))) + 256
    omitted_cross_matches = max(
        0,
        cross_package_matches
        - sum(
            entry["scope_relation"] == "cross-package"
            and entry["match_strength"] in {"exact", "signature"}
            for entry in entries
        ),
    )
    if scope_mode == "auto" and omitted_cross_matches:
        scope_hint = (
            f"{omitted_cross_matches} strong matches outside preferred scopes "
            "were omitted by the output budget; increase budget or use scope_mode='all' "
            "to inspect cross-package matches."
        )
    elif scope_fallback:
        scope_hint = (
            "Scope confidence was low; package weighting was disabled and all repository matches "
            "were ranked in this call."
        )
    elif scope_mode == "auto" and cross_package_matches:
        scope_hint = (
            f"{cross_package_matches} strong matches outside preferred scopes "
            "are retained; use scope_mode='all' to rank packages equally."
        )
    else:
        scope_hint = ""
    return {
        "engine": "tokenops-semantic-zoom",
        "query": query,
        "budget": budget,
        "approx_context_tokens": (approximate_chars + 3) // 4,
        "scan_limited": scan_limited,
        "results_truncated": len(ranked) > len(entries),
        "scope_mode": scope_mode,
        "scope_fallback": scope_fallback,
        "cross_package_matches": cross_package_matches,
        "scope_hint": scope_hint,
        "scopes": scope_summaries,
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
    relative, start, end, expected_hash, range_quality = _unref(ref_id)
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
        _invalidate_index(root)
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
        _invalidate_index(root)
        raise ValueError("source file is unavailable or is not UTF-8") from error
    if hashlib.sha256(source.encode("utf-8")).hexdigest() != expected_hash:
        _invalidate_index(root)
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
    anchors = _adjacent_comment_anchors(lines, start) if offset == 0 else []
    if offset == 0 and path.suffix.lower() == ".py":
        reserved = sum(len(item["source"]) for item in anchors)
        anchors.extend(_python_anchors(path, source, start, reserved))
    return {
        "path": relative,
        "start_line": first,
        "end_line": actual_last,
        "source": "\n".join(selected),
        "anchors": anchors,
        "complete": actual_last >= end,
        "next_offset": actual_last - start + 1,
        "sha256": expected_hash,
        "range_quality": range_quality,
        "range_complete": range_quality in {"python_ast", "brace_balanced"},
        "range_warning": (
            "Only the declaration line was located; inspect surrounding source before editing."
            if range_quality == "line"
            else (
                "Brace-balanced range; the parser is heuristic, so verify boundaries before editing."
                if range_quality == "brace_balanced"
                else ""
            )
        ),
    }
