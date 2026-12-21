"""What every call starts with, and the parts of it you never use.

Every model call sends the same start before your conversation: the agent's system prompt, its
tool definitions, the MCP servers it loaded and the skills it lists. ``checks.overhead`` prices
that start as a whole; this module names its parts and finds the ones you pay for but never call.

* **The parts** (``Start``). Where the agent's log records what it loaded at the start of a
  session (Claude Code writes the skill listing, each MCP server's tool names and instructions,
  and its system prompt as attachments), a surface's reader fills a ``Start`` per session with
  each part's size in characters.
* **Unused MCP servers and skills** (``unused``). Loaded in at least ``MIN_SESSIONS`` sessions and
  never called in the period. What each one cost is its share of every call's input cost in the
  sessions that loaded it, priced the way ``checks.overhead`` prices the whole start.
* **Configured MCP servers** (``configured``, ``never_called``). Agents whose logs do not record
  what loaded still have an MCP config file (``Surface.mcp_files``). A server set up there whose
  tools no log in the period names is unused too. Its size is not in the logs, so it has no
  figure. A missing or unreadable log flags nothing.

Sizes are characters; tokens are estimated at ``CHARS_PER_TOKEN``.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from .calls import Prompt
from .checks import _input_cost, _streams

CHARS_PER_TOKEN = 4  # English prose, which tool names, instructions and skill lines are
MIN_SESSIONS = 3  # a server or skill loaded in fewer sessions than this is not flagged
#: The parts of the start, in the order the report names them.
PARTS = (
    ("system", "system prompt"),
    ("skills", "skill list"),
    ("mcp_names", "MCP tool names"),
    ("mcp_instructions", "MCP server instructions"),
    ("agents", "subagent list"),
    ("memory", "memory files"),
)


@dataclass
class Start:
    """What one session loaded before its first reply."""

    session: str  # the same key as ``Prompt.session``
    parts: dict[str, int] = field(default_factory=dict)  # part (``PARTS``): characters
    servers: dict[str, int] = field(default_factory=dict)  # MCP server: characters it added
    skills: dict[str, int] = field(default_factory=dict)  # skill: characters of its line
    names: dict[str, str] = field(default_factory=dict)  # server key: the name the agent shows
    raw: dict[str, set[str]] = field(default_factory=dict)  # server key: names as logged


@dataclass
class Unused:
    kind: str  # "server" or "skill"
    name: str  # as the agent shows it
    sessions: int  # sessions that loaded it
    tokens: int  # its size per call, median over those sessions
    usd: float  # what re-sending it cost over the period
    aliases: tuple[str, ...] = ()  # a server's other names in the logs, as written there


def tokens(chars: float) -> int:
    return round(chars / CHARS_PER_TOKEN)


def key(name: str) -> str:
    """A server's name as its tool names spell it: ``claude.ai Gmail`` is ``claude_ai_gmail``.
    ``-`` and ``_`` are one: the same server shows as ``social-scraper`` and ``Social_Scraper``."""
    return re.sub(r"[^a-z0-9]", "_", name.lower())


def same(name: str) -> str:
    """What names one connector however it shows: ``claude.ai Gmail`` and a connector the agent
    names ``Gmail`` by its id are the same server."""
    return re.sub(r"^claude_ai_", "", key(name))


ID = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}")  # a connector added by id


def _rank(name: str) -> tuple[bool, bool, str]:
    """Which of one server's names to show: a real name, then ``claude.ai X``, then an id."""
    return (bool(ID.fullmatch(name)), same(name) != key(name), name)


def parts(starts: list[Start]) -> list[tuple[str, int]]:
    """(part, median tokens per session), largest first, for parts any session had."""
    if not starts:
        return []
    out = []
    for part, label in PARTS:
        sizes = [s.parts.get(part, 0) for s in starts]
        if any(sizes):
            out.append((label, tokens(statistics.median(sizes))))
    return sorted(out, key=lambda x: -x[1])


def _per_token(prompts: list[Prompt]) -> dict[str, float]:
    """Per session: USD per token of fixed start, summed over its main calls."""
    out: dict[str, float] = defaultdict(float)
    for (session, sub), calls in _streams(prompts).items():
        if sub:
            continue
        for c in calls:
            if c.ctx:
                out[session] += _input_cost(c) / c.ctx
    return out


def unused(
    starts: list[Start],
    prompts: list[Prompt],
    called_servers: set[str],
    used_skills: set[str],
    min_sessions: int = MIN_SESSIONS,
) -> list[Unused]:
    """Servers and skills loaded in at least ``min_sessions`` sessions and never used, costliest
    first. ``called_servers`` are ``key``s; ``used_skills`` are skill names, with or without a
    plugin prefix (``plugin:skill``)."""
    rate = _per_token(prompts)
    # a server's best name over all sessions: one that loaded a connector by id alone still
    # learns the name another session read from its instructions
    every: dict[str, set[str]] = defaultdict(set)
    for s in starts:
        for k in s.servers:
            every[k].add(s.names.get(k, k))
    best = {k: min(n, key=_rank) for k, n in every.items()}
    raw: dict[str, set[str]] = defaultdict(set)  # every name one server was logged under
    for s in starts:
        for k, logged in s.raw.items():
            raw[same(best.get(k, k))] |= logged
    called = {same(best.get(k, k)) for k in called_servers} | {same(k) for k in called_servers}
    used = {s.lower() for s in used_skills}
    used |= {s.split(":")[-1] for s in used}
    # one server under several names (an id and ``claude.ai X``) is one entry, by its best name
    seen: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    names: dict[tuple[str, str], set[str]] = defaultdict(set)
    for s in starts:
        for k, chars in s.servers.items():
            name = best[k]
            if k not in called_servers and same(name) not in called:
                seen[("server", same(name))][s.session] += chars
                names[("server", same(name))].add(name)
        for name, chars in s.skills.items():
            if chars and name.lower() not in used and name.lower().split(":")[-1] not in used:
                seen[("skill", name)][s.session] += chars
                names[("skill", name)].add(name)
    shown = {at: min(found, key=_rank) for at, found in names.items()}
    found = [
        Unused(
            kind,
            shown[(kind, k)],
            len(where),
            tokens(statistics.median(where.values())),
            sum(rate.get(session, 0.0) * tokens(chars) for session, chars in where.items()),
            tuple(sorted(raw[k] - {shown[(kind, k)]})) if kind == "server" else (),
        )
        for (kind, k), where in seen.items()
        if len(where) >= min_sessions
    ]
    return sorted(found, key=lambda u: (-u.usd, -u.tokens, u.name))


# ---- MCP config files, for agents whose logs do not record what loaded ---------------------- #

_TOML_TABLE = re.compile(r"^\s*\[mcp_servers\.(\"[^\"]+\"|[A-Za-z0-9_-]+)\]\s*$")
_TOML_OFF = re.compile(r"^\s*enabled\s*=\s*false\b")


def _toml_servers(text: str) -> list[str]:
    """``[mcp_servers.<name>]`` tables (Codex), less those with ``enabled = false``."""
    names: list[str] = []
    current = None
    off: set[str] = set()
    for line in text.splitlines():
        m = _TOML_TABLE.match(line)
        if m:
            current = m[1].strip('"')
            names.append(current)
        elif line.lstrip().startswith("["):
            current = None
        elif current and _TOML_OFF.match(line):
            off.add(current)
    return [n for n in names if n not in off]


def _json_servers(data: object, path: tuple[str, ...]) -> list[str]:
    """The servers under ``path`` in a JSON config, less those marked off."""
    for part in path:
        data = data.get(part) if isinstance(data, dict) else None
    if not isinstance(data, dict):
        return []
    return [
        name
        for name, spec in data.items()
        if isinstance(spec, dict)
        and not (path[-1] == "mcp" and name == "servers")  # opencode v2 nests them there
        and not (spec.get("disabled") or spec.get("enabled") is False)
    ]


def _jsonc(text: str) -> object:
    """JSON, or JSON with whole-line ``//`` comments, ``/* */`` blocks and trailing commas."""
    try:
        return json.loads(text)
    except ValueError:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        text = re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE)
        return json.loads(re.sub(r",(\s*[}\]])", r"\1", text))


def configured(files: tuple[str, ...], cwd: str | None = None) -> dict[str, str]:
    """MCP servers set up in an agent's config files: name: the file that sets it up.

    Each entry of ``files`` is ``path#key.key`` (a JSON object of servers under those keys) or
    ``path#toml`` (Codex's ``[mcp_servers.*]`` tables). ``~`` is the home folder and ``{cwd}``
    the project the doctor runs in. Files that are missing or unreadable are skipped.
    """
    out: dict[str, str] = {}
    for entry in files:
        where, _, keys = entry.partition("#")
        if "{cwd}" in where and not cwd:
            continue
        path = os.path.expanduser(where.replace("{cwd}", cwd or ""))
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            names = (
                _toml_servers(text)
                if keys == "toml"
                else _json_servers(_jsonc(text), tuple(keys.split(".")))
            )
        except (OSError, ValueError):
            continue
        for name in names:
            out.setdefault(name, path)
    return out


def recent(paths: list[str], days: int) -> list[str]:
    """The log files written to in the last ``days`` days."""
    return written_since(paths, time.time() - days * 86400)


def written_since(paths: list[str], since: float) -> list[str]:
    """The log files written to after ``since``."""
    out = []
    for path in paths:
        try:
            if os.path.getmtime(path) >= since:
                out.append(path)
        except OSError:
            continue
    return out


class Text(str):
    """A log already read (opencode keeps its sessions in a database), in place of its path."""


def _read(log: str) -> str:
    if isinstance(log, Text):
        return log
    with open(log, encoding="utf-8", errors="ignore") as f:
        return f.read()


def in_project(paths: list[str], project: str, folder: Callable[[str], str]) -> list[str]:
    """The logs of sessions that ran in ``project`` or a folder below it (all for ''). ``folder``
    reads where a log's session ran; a log that does not say is kept, so a call in it counts."""
    if not project:
        return paths
    top = os.path.normcase(os.path.abspath(project)).rstrip(os.sep) + os.sep

    def inside(path: str) -> bool:
        at = folder(path)
        return not at or (os.path.normcase(os.path.abspath(at)) + os.sep).startswith(top)

    return [p for p in paths if inside(p)]


def _patterns(name: str) -> re.Pattern:
    """How agents name a server's tools in their logs: ``mcp__s__tool`` (Claude Code, Codex),
    ``mcp_s_tool``, ``s__tool`` (Gemini CLI on a name clash), ``s_tool`` (opencode), ``s-tool``,
    ``tool (s MCP Server)`` (Gemini CLI's display name) or a ``server`` field."""
    alts = {re.escape(name), re.escape(key(name))}
    s = "(?:" + "|".join(sorted(alts)) + ")"
    return re.compile(
        rf"mcp__{s}__|mcp_{s}_|\"{s}(?:__|_|-)|\({s} MCP Server\)"
        rf"|\"(?:mcp_?)?server(?:_?name)?\"\s*:\s*\"{s}\"",
        re.IGNORECASE,
    )


def _any(pattern: str, name: str) -> re.Pattern:
    if "{name}" not in pattern:
        return re.compile(pattern)
    word = rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])"
    return re.compile(pattern.replace("{name}", word), re.IGNORECASE)


def never_called(servers: dict[str, str], logs: list[str], any_mcp: str = "") -> list[str]:
    """The servers whose tools no log file names, sorted. A file that cannot be read counts as
    naming every server, so a server is never called unused on missing evidence. Where the log
    names no server (``any_mcp``, a pattern for any MCP call), any MCP call counts for all."""
    if not logs:
        return []  # no sessions: no evidence either way
    left = {name: _any(any_mcp, name) if any_mcp else _patterns(name) for name in servers}
    for path in logs:
        if not left:
            break
        try:
            text = _read(path)
        except OSError:
            return []
        left = {n: p for n, p in left.items() if not p.search(text)}
    return sorted(left)


# ---- calls per MCP tool --------------------------------------------------------------------- #


def tool_of(name: str, servers: list[str]) -> tuple[str, str] | None:
    """(server, tool) from a tool's name as an agent logs it (``_patterns``), or None. The longest
    server name that fits wins: ``git_hub`` before ``git``."""
    for server in sorted(servers, key=len, reverse=True):
        s = "|".join(sorted({re.escape(server), re.escape(key(server))}))
        m = re.match(
            rf"(?:mcp__(?:{s})__|mcp_(?:{s})_|(?:{s})(?:__|_|-))(.+)$", name, re.IGNORECASE
        )
        if m:
            return server, m[1]
    return None


def tool_counts(calls: dict[str, int], most: int = 4) -> str:
    """``create_issue 12, list_issues 3 and 2 more tools``, most called first."""
    top = sorted(calls.items(), key=lambda x: (-x[1], x[0]))
    shown = ", ".join(f"{tool} {n:,}" for tool, n in top[:most])
    rest = len(top) - most
    return shown + (f" and {rest} more tool{'s' if rest > 1 else ''}" if rest > 0 else "")


def by_server(tool_calls: dict[str, int]) -> dict[str, dict[str, int]]:
    """Claude Code's calls per tool (``mcp__server__tool``) as {server: {tool: calls}}."""
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for name, n in tool_calls.items():
        m = re.match(r"mcp__(.+?)__(.+)$", name)
        if m:
            out[m[1]][m[2]] = n
    return dict(out)


def called_in(log: str, servers: set[str]) -> bool:
    """Whether a Claude Code transcript has a call to one of ``servers`` (``key``s). Unlike a tool
    the session only listed, a call has the tool's ``name``. A file that cannot be read counts."""
    try:
        text = _read(log)
    except OSError:
        return True
    return any(key(m[1]) in servers for m in re.finditer(r'"name":\s*"mcp__(.+?)__', text))


def _calls(o: object) -> Iterator[tuple[str, str, str]]:
    """(call id, server or '', tool) for every tool call in one log record: Gemini CLI's
    ``toolCalls``, Qwen Code's ``functionCall``, Codex's ``function_call`` and
    ``mcp_tool_call_end``, and opencode's ``tool`` parts."""
    if isinstance(o, list):
        for x in o:
            yield from _calls(x)
        return
    if not isinstance(o, dict):
        return
    kind = o.get("type")
    call = o.get("invocation")
    if kind == "mcp_tool_call_end" and isinstance(call, dict):
        yield str(o.get("call_id") or ""), str(call.get("server")), str(call.get("tool"))
        return
    if kind == "function_call" and o.get("name"):
        space = str(o.get("namespace") or "")
        yield str(o.get("call_id") or ""), "", space + str(o["name"])
        return
    if kind == "tool" and isinstance(o.get("tool"), str):
        yield str(o.get("callID") or ""), "", o["tool"]
        return
    for x in o.get("toolCalls") or []:
        if isinstance(x, dict) and x.get("name"):
            yield str(x.get("id") or ""), "", str(x["name"])
    call = o.get("functionCall")
    if isinstance(call, dict) and call.get("name"):
        yield str(call.get("id") or ""), "", str(call["name"])
    for k, v in o.items():
        if k not in ("toolCalls", "functionCall") and isinstance(v, (dict, list)):
            yield from _calls(v)


def mcp_calls(servers: list[str], logs: list[str]) -> dict[str, dict[str, int]]:
    """Calls per tool of each MCP server, as the logs name them: {server: {tool: calls}}."""
    out: dict[str, Counter] = defaultdict(Counter)
    by_key = {key(s): s for s in servers}
    seen: set[str] = set()
    for log in logs if servers else []:
        try:
            text = _read(log)
        except OSError:
            continue
        for raw in [text] if log.endswith(".json") else text.splitlines():
            if not any(k in raw for k in ('"toolCalls"', "functionCall", "_call", '"tool"')):
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            for call_id, server, name in _calls(record):
                if server:
                    found = (by_key[key(server)], name) if key(server) in by_key else None
                else:
                    found = tool_of(name, servers)
                if found is None or (call_id and call_id in seen):
                    continue
                seen.add(call_id)
                out[found[0]][found[1]] += 1
    return {s: dict(c.most_common()) for s, c in out.items()}
