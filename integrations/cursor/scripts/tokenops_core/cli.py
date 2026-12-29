"""The command line every plugin shares: doctor, saver and prices.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops doctor --format ansi|text|plain|markdown  Terminal colour, plain text, or Markdown for a chat
tokenops doctor --card [FILE.svg]          Also write a picture of the summary, to share
tokenops doctor --session last|ID          One session on its own (IDs are in the sessions table)
tokenops saver [on|off|status]             Saver mode
tokenops saver set <saver> on|off|ab       One saver's setting; ab = on in half of sessions, to measure
tokenops saver cap <dollars> [session|day|week|<N>h] [now] [project] [model <name>]
                                           Stop the agent at a spend cap; several can be set
tokenops saver cap +<dollars>              Go on, for this much more from now
tokenops saver cap off [number]            Remove every cap, or one by its number in status
tokenops saver trim <tokens> | trim off     Trim tool results over this size (default 8000)
tokenops saver set mcp on|off              Switch off MCP servers you never call or that never start,
                                           at the start of a session
tokenops saver mcp                         What that did, and what it would do next (changes nothing)
tokenops saver mcp restore <name>|all      Turn a server back on; it is then left alone for 14 days
tokenops saver-eval                        What each saver saved or cost, and which to turn off
tokenops prices [status|refresh|auto on|auto off]
tokenops send-diagnostics start <days>d | stop | review | send | discard

A plugin passes what differs: how to diagnose its logs, whether RTK and caveman can run, and how to
read what one session used.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections.abc import Callable

from . import card, diagnostics, evaluate, layout, mcp_auto, modes, pricebook, settings, surface
from .doctor import Diagnosis, focus, render


def _set(words: list[str], config: dict, prompts: Callable[[int], list] = lambda _days: []) -> str:
    """Change one saver in ``config``: '' when done, else what is wrong. ``prompts``: what the
    agent's logs of the last days hold (``caps.change``)."""
    from . import caps, governor

    if words[0] in ("set", "policy"):  # ``policy <name> on|off`` is how earlier versions spelled it
        return modes.set_mode(config, words[1:])
    if words[0] == "cap" and len(words) >= 2:
        if modes.why_not("cap"):
            return modes.set_mode(config, ["cap", "on"])  # says why it cannot
        error = caps.change(words[1:], config, prompts)
        return error or (modes.set_mode(config, ["cap", "on"]) if caps.load(config) else "")
    if words[0] == "trim" and len(words) == 2:
        if words[1] == "off":
            return modes.set_mode(config, ["trim", "off"])
        if not words[1].isdigit() or int(words[1]) < governor.MIN_TRIM:
            return f"Use: trim <tokens> ({governor.MIN_TRIM} or more), or trim off"
        was = modes.mode("trim", config)
        config.setdefault("policies", {})["tool_output_cap"] = {"cap_tokens": int(words[1])}
        return modes.set_mode(config, ["trim", "ab" if was == "ab" else "on"])
    return (
        "Use: saver on | off | status | set <saver> on|off|ab | "
        "cap <dollars> [session|day|week] | cap +<dollars> | cap off | trim <tokens> | mcp [restore <name>|all]"
        + ("" if modes.why_not("skills") else " | skills [restore <name>|all]")
    )


def saver_mode(
    action: str | list[str],
    tools: Callable[[], dict[str, str]],
    hooks_note: Callable[[], str] = lambda: "",
    left: Callable[[], str] = lambda: "",
    prompts: Callable[[int], list] = lambda _days: [],
) -> str:
    """``prompts``: see ``_set``. ``hooks_note``: why the agent did not run the saver's hooks lately, or ''. ``left``: what the
    agent's own savers leave changed while they are off."""
    from . import governor, surface

    words = action.split() if isinstance(action, str) else list(action) or ["status"]
    s = surface.current()
    problem = settings.config_error()
    if problem:
        return problem
    config = settings.load_config()
    if words[0] in ("on", "off"):
        config["saver"] = words[0] == "on"
        settings.save_config(config)
    elif words[0] != "status":
        error = _set(words, config, prompts)
        if error:
            return error
        settings.save_config(config)
    command = s.saver.rsplit(" ", 1)[0]
    on = bool(config.get("saver"))
    lines = ["Saver mode is on." if on else f"Saver mode is off. Turn it on with {s.saver}"]
    note = hooks_note() if on else ""
    if note:
        lines.append(note)
    if on or words[0] != "off":
        lines += [*modes.status_lines(tools()), *governor.status_lines()]
        lines.append(
            f"Change one with {command} set <saver> on|off|ab, or in {settings.config_path()}"
        )
    if on:
        lines.append(f"Turn it all off with {command} off")
    if not on or modes.mode("mcp", config) == "off":
        servers = mcp_auto.still_off(os.getcwd())
        lines += [servers] if servers else []
    kept = left()
    if kept and (not on or modes.mode("skills", config) == "off"):
        lines.append(kept)
    return "\n".join(lines)


def main(
    argv: list[str] | None,
    diagnose: Callable[[int, int], Diagnosis],
    tools: Callable[[], dict[str, str]] = dict,
    session_usage: Callable[[str], evaluate.Session | None] = lambda _log: None,
    in_plugin: bool = True,
    hooks_note: Callable[[], str] = lambda: "",
    mcp_logs: mcp_auto.Logs = lambda _since, _project: [],
    own: dict[str, Callable[[list[str]], str]] | None = None,
    left: Callable[[], str] = lambda: "",
) -> None:
    """``mcp_logs``: the agent's logs written since a time, for the ``mcp`` saver. ``hooks_note``:
    why the agent did not run the saver's hooks lately, or '' (saver and doctor show it, so saver
    mode never looks on while nothing runs). ``own``: commands of savers only this agent has, by
    name, called as ``mcp_auto.command`` is. ``left``: what those leave changed while off."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0].isdigit() or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = ["doctor", *argv]  # `tokenops` on its own runs the doctor
    ap = argparse.ArgumentParser(prog="tokenops")
    sub = ap.add_subparsers(dest="cmd", required=True)
    doctor = sub.add_parser("doctor", help="why am I hitting my limit? (the default)")
    doctor.add_argument("since", nargs="?", type=int, help="days to look back (same as --days)")
    doctor.add_argument("--days", type=int, default=7)
    doctor.add_argument("--top", type=int, default=3, help="how many prompts to show")
    doctor.add_argument(
        "--redact", action="store_true", help="hide prompts and project names (for screenshots)"
    )
    doctor.add_argument(
        "--format",
        choices=["auto", *layout.FORMATS],
        default="auto",
        help="ansi (terminal, coloured), text (no colour), plain (no box or columns, for "
        "proportional fonts) or markdown (an agent's chat panel); "
        "auto: ansi in a terminal, else what this agent shows best",
    )
    doctor.add_argument(
        "--color", choices=["auto", "always", "never"], default="auto", help="same as --format"
    )
    doctor.add_argument(
        "--card",
        nargs="?",
        const="",
        metavar="FILE.svg",
        help="also write a small picture of the summary (no prompts, projects or paths in it)",
    )
    doctor.add_argument(
        "--session",
        metavar="last|ID",
        help="one session on its own: last, or an ID from 'Your most expensive sessions'",
    )
    saver = sub.add_parser("saver", help="on, off or status")
    saver.add_argument(
        "action",
        nargs="*",
        default=["status"],
        help="on, off, status, set, cap, trim, mcp, skills (Claude Code)",
    )
    sub.add_parser("saver-eval", help="what each saver saved or cost")
    prices = sub.add_parser("prices", help="status, refresh, auto on, auto off")
    prices.add_argument("action", nargs="*", default=["status"])
    send = sub.add_parser("send-diagnostics", help="start <days>d, stop, review, send, discard")
    send.add_argument("action", nargs="*", default=["status"])
    a = ap.parse_args(argv)
    try:
        _run(a, diagnose, tools, session_usage, in_plugin, hooks_note, mcp_logs, own or {}, left)
    except OSError as e:  # a sandbox (Codex) or a read-only home: one line, not a traceback
        print(not_saved(e), file=sys.stderr)
        sys.exit(1)


def report_format(fmt: str = "auto", color: str = "auto", in_plugin: bool = True) -> str:
    """ansi, text or markdown. ``--color always|never`` (the older flag) picks ansi or text.

    auto: ansi when printing to a terminal (unless NO_COLOR is set), else the agent's own
    ``Surface.report``: markdown where the model shows the report in a chat panel, text where a
    hook shows it as it is. Run on its own (``uvx tokenops``) into a pipe or file: text.
    """
    if fmt != "auto":
        return fmt
    if color != "auto":
        return "ansi" if color == "always" else "text"
    if sys.stdout.isatty():
        return "text" if os.environ.get("NO_COLOR") else "ansi"
    return surface.current().report if in_plugin else "text"


def utf8_stdout() -> None:
    """Write UTF-8 when stdout is a real stream with another encoding (a Windows pipe)."""
    enc = (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "")
    if enc and enc != "utf8" and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def not_saved(e: OSError) -> str:
    """One line on a file TokenOps could not write, and what to do about it."""
    where = e.filename or settings.data_key()
    why = e.strerror or type(e).__name__
    return (
        f"TokenOps could not write {where} ({why}). If your agent runs commands in a sandbox, "
        "run this command again outside the sandbox."
    )


def _run(
    a: argparse.Namespace,
    diagnose: Callable[[int, int], Diagnosis],
    tools: Callable[[], dict[str, str]],
    session_usage: Callable[[str], evaluate.Session | None],
    in_plugin: bool,
    hooks_note: Callable[[], str],
    mcp_logs: mcp_auto.Logs,
    own: dict[str, Callable[[list[str]], str]],
    left: Callable[[], str],
) -> None:
    from . import governor

    # savers with a command of their own: what they did and would do
    own = {"mcp": lambda words: mcp_auto.command(words, diagnose, mcp_logs), **own}

    if a.cmd == "send-diagnostics":
        print(diagnostics.command(a.action, diagnose, session_usage, tools))
        return
    if a.cmd == "saver" and a.action[1:] == ["scan"] and a.action[0] in own:
        own[a.action[0]](["scan"])  # in the background: prints nothing
        return
    ready = diagnostics.ready_note()
    if ready:
        print(ready + "\n")
    waiting = mcp_auto.waiting_note()
    if waiting:
        print(waiting + "\n")
    if a.cmd == "saver" and a.action and a.action[0] in own:
        print(own[a.action[0]](a.action[1:]))
        return
    if a.cmd == "saver":
        was = {name: modes.mode(name) for name in own}
        print(saver_mode(a.action, tools, hooks_note, left, lambda days: diagnose(days, 1).prompts))
        for name, command in own.items():
            if was[name] != "on" and modes.mode(name) == "on":
                command(["scan"])  # say now what the next session start does
                print("\n" + command([]))
        return
    if a.cmd == "saver-eval":
        print(evaluate.report(session_usage))
        return
    if a.cmd == "prices":
        print(pricebook.command(" ".join(a.action)))
        return
    fmt = report_format(a.format, a.color, in_plugin)
    if fmt == "markdown":
        utf8_stdout()  # the agent reads Markdown as UTF-8; Windows pipes default to cp1252
    # a hook that captures the report in memory (StringIO) has no encoding and can take Unicode
    encoding = getattr(sys.stdout, "encoding", None)
    ascii_only = encoding is not None and "utf" not in encoding.lower()
    width = shutil.get_terminal_size((88, 24)).columns if sys.stdout.isatty() else 88
    nudge = pricebook.before_report()
    days = a.since or a.days
    d = diagnose(days, a.top)
    d.saved = governor.saved(days)
    if a.session:
        one = focus(d, a.session, a.top)
        if one is None:
            ids = ", ".join(r.short for r in d.sessions_by_cost[:5])
            print(f"No single session matches {a.session!r} in the last {days} days. Try: {ids}")
            return
        d = one
    text = "text" if fmt == "ansi" else fmt
    print(render(d, a.redact, fmt == "ansi", ascii_only, in_plugin, text, width))
    note = hooks_note() if settings.load_config().get("saver") else ""
    if note:
        print("\n" + note)
    if a.card is not None:
        print(card.write(d, a.card))
    if nudge:
        print(nudge)
