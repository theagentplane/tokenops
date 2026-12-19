"""The command line every plugin shares: doctor, saver and prices.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops doctor --card [FILE.svg]          Also write a picture of the summary, to share
tokenops doctor --session last|ID          One session on its own (IDs are in the sessions table)
tokenops saver [on|off|status]             Saver mode
tokenops saver set <saver> on|off|ab       One saver's setting; ab = on in half of sessions, to measure
tokenops saver cap <dollars> [day|session] | cap off      Hold the next prompt at a spend cap
tokenops saver trim <tokens> | trim off     Trim tool results over this size (default 8000)
tokenops saver-eval                        What each saver saved or cost, and which to turn off
tokenops prices [status|refresh|auto on|auto off]
tokenops send-diagnostics start <days>d | stop | review | send | discard

A plugin passes what differs: how to diagnose its logs, whether RTK and caveman can run, and how to
read what one session used.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

from . import card, diagnostics, evaluate, modes, pricebook, settings
from .doctor import Diagnosis, focus, render


def _set(words: list[str], config: dict) -> str:
    """Change one saver in ``config``: '' when done, else what is wrong."""
    from . import governor

    if words[0] in ("set", "policy"):  # ``policy <name> on|off`` is how earlier versions spelled it
        return modes.set_mode(config, words[1:])
    if words[0] == "cap" and len(words) >= 2:
        if modes.why_not("cap"):
            return modes.set_mode(config, ["cap", "on"])  # says why it cannot
        if words[1] == "off":
            config.pop("cap", None)
            return ""
        try:
            usd = float(words[1].lstrip("$"))
        except ValueError:
            return f"Not a dollar amount: {words[1]}"
        per = words[2] if len(words) > 2 else "session"
        if usd <= 0 or per not in ("day", "session"):
            return "Use: cap <dollars> [day|session], or cap off"
        config["cap"] = {"usd": usd, "per": per}
        return modes.set_mode(config, ["cap", "on"])
    if words[0] == "trim" and len(words) == 2:
        if words[1] == "off":
            return modes.set_mode(config, ["trim", "off"])
        if not words[1].isdigit() or int(words[1]) < governor.MIN_TRIM:
            return f"Use: trim <tokens> ({governor.MIN_TRIM} or more), or trim off"
        was = modes.mode("trim", config)
        config.setdefault("policies", {})["tool_output_cap"] = {"cap_tokens": int(words[1])}
        return modes.set_mode(config, ["trim", "ab" if was == "ab" else "on"])
    return (
        "Use: saver on | off | status | set <saver> on|off|ab | cap <dollars> [day|session] | "
        "trim <tokens>"
    )


def saver_mode(
    action: str | list[str],
    tools: Callable[[], dict[str, str]],
    hooks_note: Callable[[], str] = lambda: "",
) -> str:
    """``hooks_note``: why the agent did not run the saver's hooks lately, or ''."""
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
        error = _set(words, config)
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
    return "\n".join(lines)


def main(
    argv: list[str] | None,
    diagnose: Callable[[int, int], Diagnosis],
    tools: Callable[[], dict[str, str]] = dict,
    session_usage: Callable[[str], evaluate.Session | None] = lambda _log: None,
    in_plugin: bool = True,
    hooks_note: Callable[[], str] = lambda: "",
) -> None:
    """``hooks_note``: why the agent did not run the saver's hooks lately, or '' (saver and doctor
    show it, so saver mode never looks on while nothing runs)."""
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
    doctor.add_argument("--color", choices=["auto", "always", "never"], default="auto")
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
        "action", nargs="*", default=["status"], help="on, off, status, set, cap, trim"
    )
    sub.add_parser("saver-eval", help="what each saver saved or cost")
    prices = sub.add_parser("prices", help="status, refresh, auto on, auto off")
    prices.add_argument("action", nargs="*", default=["status"])
    send = sub.add_parser("send-diagnostics", help="start <days>d, stop, review, send, discard")
    send.add_argument("action", nargs="*", default=["status"])
    a = ap.parse_args(argv)
    try:
        _run(a, diagnose, tools, session_usage, in_plugin, hooks_note)
    except OSError as e:  # a sandbox (Codex) or a read-only home: one line, not a traceback
        print(not_saved(e), file=sys.stderr)
        sys.exit(1)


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
) -> None:
    from . import governor

    if a.cmd == "send-diagnostics":
        print(diagnostics.command(a.action, diagnose, session_usage, tools))
        return
    ready = diagnostics.ready_note()
    if ready:
        print(ready + "\n")
    if a.cmd == "saver":
        print(saver_mode(a.action, tools, hooks_note))
        return
    if a.cmd == "saver-eval":
        print(evaluate.report(session_usage))
        return
    if a.cmd == "prices":
        print(pricebook.command(" ".join(a.action)))
        return
    color = a.color == "always" or (
        a.color == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    ascii_only = "utf" not in (getattr(sys.stdout, "encoding", "") or "").lower()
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
    print(render(d, a.redact, color, ascii_only, in_plugin))
    note = hooks_note() if settings.load_config().get("saver") else ""
    if note:
        print("\n" + note)
    if a.card is not None:
        print(card.write(d, a.card))
    if nudge:
        print(nudge)
