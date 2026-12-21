"""How the doctor report is laid out: the answer on top, the details below, in two writers.

``doctor.render`` fills a ``Report``; ``text`` writes it for a terminal (ANSI colour when asked,
plain ASCII when the console cannot show Unicode) and ``markdown`` for an agent's chat panel, which
renders Markdown but not ANSI. Both keep the same order: the headline, three key figures and the
change to make first; the other changes; then prompts, sessions and where usage goes; then how to
share it, warn next time and report an issue.
"""

from __future__ import annotations

import datetime as dt
import platform
import re
import textwrap
from dataclasses import dataclass, field
from urllib.parse import urlencode

from . import surface
from .calls import Prompt, _clip, _k, _n, prompt_lines, spend, usd
from .checks import SessionRow

ISSUES = "https://github.com/theagentplane/tokenops/issues/new"
SLACK = "https://app.slack.com/t/theagentplane/join/NVLPRTN29bj"  # the feedback group
FORMATS = ("ansi", "text", "plain", "markdown")
HIGH, MID, LOW = "high", "mid", "low"  # how much a finding moves the limit


def level(share: float) -> str:
    """A finding's weight from its share of usage: at least 30% high, 10% medium."""
    return HIGH if share >= 0.3 else MID if share >= 0.1 else LOW


@dataclass
class Figure:
    label: str
    value: str
    note: str = ""
    level: str = ""


@dataclass
class Fix:
    text: str
    level: str = MID


@dataclass
class Report:
    scope: str  # "last 7 days, 5 sessions, 39 prompts, $80 at API list prices"
    headline: str
    headline_level: str
    headline_more: str = ""  # a second line under the headline, or ""
    figures: list[Figure] = field(default_factory=list)
    fixes: list[Fix] = field(default_factory=list)  # the first is "Do this first"
    prompts: list[Prompt] = field(default_factory=list)
    prompts_share: float = 0.0
    sessions: list[SessionRow] = field(default_factory=list)
    total: float = 0.0
    usage: list[tuple[str, float]] = field(default_factory=list)  # (row, share), largest first
    usage_note: str = ""
    share: str = ""  # the line to paste, or "" for one session
    warn: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    issue: str = ISSUES
    redact: bool = False


def issue_url(version: str) -> str:
    """A new GitHub issue on the doctor's form, filled with the agent, version and OS only."""
    query = {
        "template": "doctor_report.yml",
        "agent": surface.current().name,
        "version": version,
        "os": platform.system(),
    }
    return f"{ISSUES}?{urlencode(query)}"


# ---- terminal ------------------------------------------------------------------------------- #

_ANSI = {HIGH: "1;31", MID: "1;33", LOW: "2", "good": "1;32", "": "1"}
_ASCII = str.maketrans({"─": "-", "│": "|", "╭": "+", "╮": "+", "╰": "+", "╯": "+", "●": "*",
                        "▶": ">", "█": "#", "░": ".", "·": "-", "→": "->"})  # fmt: skip


def text(r: Report, color: bool = False, ascii_only: bool = False, width: int = 88) -> str:
    """The report for a terminal: a box, the highlights, then the details."""
    s = surface.current()
    width = max(64, min(width, 100))

    def c(code: str, t: str) -> str:
        return f"\033[{code}m{t}\033[0m" if color and t else t

    def wrap(t: str, first: str, rest: str) -> list[str]:
        return textwrap.wrap(t, width - 2, initial_indent=first, subsequent_indent=rest) or [first]

    def rule(title: str = "") -> str:
        head = f"── {title} " if title else ""
        return c("2", "  " + head + "─" * (width - 4 - len(head)))

    inner = width - 4
    box = [c("1", "╭─ " + f"TokenOps doctor · {s.name} ".ljust(inner, "─") + "╮")]
    for i, line in enumerate(["Why am I hitting my limit?", *_pack(r.scope, inner - 1)]):
        box.append(c("1", "│ ") + c("1" if i == 0 else "2", line.ljust(inner)) + c("1", " │"))
    box.append(c("1", "╰" + "─" * (width - 2) + "╯"))

    out = ["", *box, ""]
    head = wrap(r.headline, "  ● ", "    ")
    out += [c(_ANSI[r.headline_level], head[0][:4]) + c("1", head[0][4:])]
    out += [c("1", x) for x in head[1:]]
    if r.headline_more:
        out += wrap(r.headline_more, "    ", "    ")
    if r.figures:
        col = max(18, (width - 4) // len(r.figures))
        cells = [(f.label, f.value, f.note, f.level) for f in r.figures]
        out += [""]
        out.append("    " + "".join(c("2", lab[: col - 2].ljust(col)) for lab, *_ in cells))
        out.append(
            "    "
            + "".join(
                c(_ANSI[lv], v[: col - 2]) + " " * (col - len(v[: col - 2]))
                for _, v, _, lv in cells
            )  # fmt: skip
        )
        if any(n for *_, n, _ in cells):
            out.append("    " + "".join(c("2", n[: col - 2].ljust(col)) for _, _, n, _ in cells))
    top = 1 if r.fixes and r.fixes[0].level != LOW else 0  # a minor finding is never "first"
    if top:
        first = wrap(r.fixes[0].text, "  ▶ Do this first: ", "    ")
        out += ["", c("1;32", first[0][:19]) + c("1", first[0][19:]), *first[1:]]
    elif r.fixes:
        out += [
            "",
            c("1;32", "  ▶ Nothing to change first:") + " no finding below moves your limit much.",
        ]
    if len(r.fixes) > top:
        out += ["", c("1", "  More to change" if top else "  Smaller findings")]
        for i, f in enumerate(r.fixes[top:], top + 1):
            lines = wrap(f.text, f"    {i}. ", "       ")
            if f.level == LOW:
                out += [c("2", x) for x in lines]
            else:
                out += [c(_ANSI[f.level], lines[0][:7]) + lines[0][7:], *lines[1:]]

    out += ["", rule("Details"), ""]
    if r.prompts:
        many = len(r.prompts) > 1
        title = (
            f"  Your {len(r.prompts)} most expensive prompts"
            if many
            else "  Your most expensive prompt"
        )
        out += [c("1", title) + c("2", f"  ({100 * r.prompts_share:.0f}% of usage)"), ""]
        out += prompt_lines(r.prompts, r.redact, color, ascii_only)
    out += _session_text(r, c)
    out.append(c("1", "  Where your usage goes"))
    full, empty = ("#", ".") if ascii_only else ("█", "░")
    for name, share in r.usage:
        if share < 0.005:
            continue
        n = round(20 * share)
        out.append(f"    {c(_ANSI[level(share)] if n else '2', full * n)}{c('2', empty * (20 - n))}"
                   f"  {100 * share:>3.0f}%  {name}")  # fmt: skip
    if r.usage_note:
        out.append(c("2", f"    {r.usage_note}"))

    out += ["", rule()]
    if r.share:
        out += [c("1", "  Share yours: ") + r.share]
    out += [c("2", w) for w in r.warn]
    out.append(c("2", "  Something wrong? Report an issue: ") + _link(r.issue, color))
    out.append(c("2", "  Feedback or questions? Join us on Slack: ") + _link(SLACK, color))
    out += [c("2", n if n.startswith("  ") else f"  {n}") for n in r.notes]
    out.append("")
    body = "\n".join(line.rstrip() for line in out)
    return body.translate(_ASCII) if ascii_only else body


def _pack(t: str, width: int) -> list[str]:
    """Lines of at most ``width``, broken only after a comma, so no figure is split."""
    lines = [""]
    for part in t.split(", "):
        add = f"{lines[-1]}, {part}" if lines[-1] else part
        if len(add) > width and lines[-1]:
            lines[-1] += ","
            lines.append(part)
        else:
            lines[-1] = add
    return lines


def _link(url: str, color: bool) -> str:
    """The URL, clickable (OSC 8) in terminals that support it when colour is on."""
    return f"\033]8;;{url}\033\\{url}\033]8;;\033\\" if color else url


def _session_text(r: Report, c) -> list[str]:
    rows = r.sessions
    if len(rows) < 2:
        return []
    total = r.total or 1e-9
    names: dict[str, str] = {}
    out = [c("1", "  Your most expensive sessions"), ""]
    for row in rows[:3]:
        names.setdefault(row.project, f"project {chr(65 + len(names) % 26)}")
        project = names[row.project] if r.redact else row.project[:18]
        when = dt.datetime.fromtimestamp(row.start).strftime("%a %H:%M")
        out.append(
            f"    {100 * row.cost / total:>3.0f}%  {usd(row.cost):>8}  {row.short}  {when}  "
            f"{c('34', project)}  {_clip(row.first, r.redact, 30)}"
        )
        out.append(
            f"                         {_n(row.prompts, 'prompt')}, {_n(row.calls, 'model call')}, "
            f"context up to {_k(row.peak)}"
        )
    out += ["", f"  See one session: {surface.current().doctor} --session {rows[0].short}", ""]
    return out


# ---- plain text in a proportional font ---------------------------------------------------- #


def plain(r: Report, ascii_only: bool = False) -> str:
    """The report as short plain lines with no box, columns or bars: for a surface that shows text
    in a proportional font (Antigravity's App and IDE), where aligned columns break."""
    s = surface.current()
    window = s.window

    def wrap(t: str, first: str = "", rest: str = "") -> list[str]:
        return [first + t]  # one line each: the app wraps it to its own width

    out = [f"TokenOps doctor · {s.name} · Why am I hitting my limit?", r.scope, ""]
    out += wrap(r.headline, "● ", "  ")
    if r.headline_more:
        out += wrap(r.headline_more, "  ", "  ")
    if r.figures:
        out += [""] + [
            f"{f.label}: {f.value}" + (f" ({f.note})" if f.note else "") for f in r.figures
        ]
    top = 1 if r.fixes and r.fixes[0].level != LOW else 0
    if top:
        out += [""] + wrap(r.fixes[0].text, "▶ Do this first: ", "  ")
    elif r.fixes:
        out += ["", "▶ Nothing to change first: no finding below moves your limit much."]
    if len(r.fixes) > top:
        out += ["", "More to change" if top else "Smaller findings"]
        for i, f in enumerate(r.fixes[top:], top + 1):
            out += wrap(f.text, f"{i}. ")
    out += ["", "Details"]
    if r.prompts:
        out += ["", f"Most expensive prompts ({100 * r.prompts_share:.0f}% of usage)"]
        names: dict[str, str] = {}
        for i, p in enumerate(r.prompts, 1):
            names.setdefault(p.project, f"project {chr(65 + len(names) % 26)}")
            project = names[p.project] if r.redact else p.project[:18]
            when = dt.datetime.fromtimestamp(p.ts or 0).strftime("%a %H:%M")
            calls = _n(sum(x.n for x in p.calls), "model call")
            out += wrap(
                f"{spend(p.cost)} · {when} · {project} · {_clip(p.text, r.redact)}", f"{i}. "
            )
            out += wrap(
                f"{p.cause}: {'; '.join(p.detail)}. {calls}, {100 * p.window_share:.0f}% of that "
                f"{window}, {p.times_median:,.0f}x your typical prompt.",
                "   ",
            )
            out += wrap(f"→ {p.better}", "   ")
    if len(r.sessions) >= 2:
        out += ["", "Most expensive sessions"]
        names = {}
        for row in r.sessions[:3]:
            names.setdefault(row.project, f"project {chr(65 + len(names) % 26)}")
            project = names[row.project] if r.redact else row.project[:18]
            out += wrap(
                f"{100 * row.cost / (r.total or 1e-9):.0f}% · {usd(row.cost)} · {project} · "
                f"{_n(row.prompts, 'prompt')}, up to {_k(row.peak)} context · id {row.short}",
                "- ",
                "  ",
            )
        out.append(f"One session: {s.doctor} --session {r.sessions[0].short}")
    out += ["", "Where your usage goes"]
    out += [f"- {100 * v:.0f}% {name}" for name, v in r.usage if v >= 0.005]
    if r.usage_note:
        out.append(r.usage_note)
    out.append("")
    if r.share:
        out += wrap(f"Share yours: {r.share}", "", "")
    out += [w.strip() for w in r.warn]
    out += [
        f"Something wrong? Report an issue: {r.issue}",
        f"Feedback or questions? Join us on Slack: {SLACK}",
    ]
    out += [n.strip() for n in r.notes]
    body = "\n".join(out)
    return body.translate(_ASCII) if ascii_only else body


# ---- chat panels ---------------------------------------------------------------------------- #

_DOT = {HIGH: "🔴", MID: "🟠", LOW: "⚪", "good": "🟢", "": ""}
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>|#])")


def esc(t: str) -> str:
    """Text from a log (a prompt, a project) made safe to put in Markdown as it is."""
    return _MD_SPECIAL.sub(r"\\\1", t.replace("\n", " "))


def markdown(r: Report) -> str:
    """The report for an agent's chat panel: the same order, as Markdown."""
    s = surface.current()
    dot = _DOT[r.headline_level]
    h3, h4 = _heads(s)
    out = [
        h3(f"{dot} {r.headline}".strip()),
        "",
        f"*TokenOps doctor · {s.name} · {r.scope}*",
    ]
    if r.headline_more:
        out += ["", r.headline_more]
    if r.figures:
        out += [
            "",
            "| " + " | ".join(f.label for f in r.figures) + " |",
            "|" + "---|" * len(r.figures),
            "| "
            + " | ".join(
                f"{_DOT[f.level] + ' ' if f.level in (HIGH, MID) else ''}**{f.value}**"
                + (f"{'<br>' if s.md_headings else ' · '}{f.note}" if f.note else "")
                for f in r.figures
            )
            + " |",
        ]
    top = 1 if r.fixes and r.fixes[0].level != LOW else 0
    if top:
        out += ["", f"**✅ Do this first:** {_code(r.fixes[0].text)}"]
    elif r.fixes:
        out += ["", "**✅ Nothing to change first:** no finding below moves your limit much."]
    if len(r.fixes) > top:
        out += ["", "**More to change**" if top else "**Smaller findings**", ""]
        out += [
            f"{i}. {_DOT[f.level]} {_code(f.text)}" for i, f in enumerate(r.fixes[top:], top + 1)
        ]
    if r.prompts:
        many = len(r.prompts) > 1
        head = (
            f"Your {len(r.prompts)} most expensive prompts"
            if many
            else "Your most expensive prompt"
        )
        out += ["", "---", "", h4(f"{head} ({100 * r.prompts_share:.0f}% of usage)"), ""]
        out += _prompts_md(r)
    out += _sessions_md(r)
    out += ["", h4("Where your usage goes"), ""]
    for name, share in r.usage:
        if share < 0.005:
            continue
        n = round(20 * share)
        out.append(f"- `{'█' * n}{'░' * (20 - n)}` **{100 * share:.0f}%** {name}")
    if r.usage_note:
        out += ["", f"*{r.usage_note.strip('() ')}*"]
    out += ["", "---", ""]
    if r.share:
        out += [f"**Share yours:** {r.share}", ""]
    out += [_code(w.strip()) for w in r.warn]
    out += ["", f"Something wrong? [Report an issue]({r.issue}) (sends nothing until you submit)  "]
    out += [f"Feedback or questions? [Join us on Slack]({SLACK})"]
    if r.notes:
        out += ["", *(f"*{n.strip()}*  " for n in r.notes)]
    return "\n".join(out).rstrip() + "\n"


def _heads(s: surface.Surface):
    """Writers for the report's headline and section heads.

    Headings where the agent renders them; bold lines where it prints a heading's ``#`` marks as
    they are (the Codex CLI, card b34).
    """
    if s.md_headings:
        return (lambda t: f"### {t}"), (lambda t: f"#### {t}")
    return (lambda t: f"**{t}**"), (lambda t: f"**{t}**")


def _code(t: str) -> str:
    """Commands and settings in a fix (/clear, "promptCacheTtl": "5m") as inline code."""
    s = surface.current()
    names = {s.clear, s.compact, s.saver, s.doctor, s.prices, s.share}
    commands = (n for n in names if n.startswith(("/", "$", "uvx ")))  # not "a new chat"
    for name in sorted(commands, key=len, reverse=True):
        t = re.sub(rf"(?<![\w`/-]){re.escape(name)}(?![\w`-])", f"`{name}`", t)
    return re.sub(r'("\w+": "\w+")', r"`\1`", t)


def _prompts_md(r: Report) -> list[str]:
    window = surface.current().window
    names: dict[str, str] = {}
    out: list[str] = []
    for i, p in enumerate(r.prompts, 1):
        names.setdefault(p.project, f"project {chr(65 + len(names) % 26)}")
        project = names[p.project] if r.redact else p.project[:18]
        when = dt.datetime.fromtimestamp(p.ts or 0).strftime("%a %H:%M")
        subs = sum(x.sub for x in p.calls)
        calls = _n(sum(x.n for x in p.calls), "model call") + (
            f" ({subs} by subagents)" if subs else ""
        )
        detail = "; ".join(p.detail)
        out += [
            f"{i}. **{spend(p.cost)}** · {when} · {esc(project)} · {esc(_clip(p.text, r.redact))}  ",
            f"   **{p.cause}**: {esc(detail)}. {calls}, {100 * p.window_share:.0f}% of that "
            f"{window}, {p.times_median:,.0f}x your typical prompt.  ",
            f"   → {esc(p.better)}",
        ]
    return out


def _sessions_md(r: Report) -> list[str]:
    rows = r.sessions
    if len(rows) < 2:
        return []
    total = r.total or 1e-9
    names: dict[str, str] = {}
    out = ["", _heads(surface.current())[1]("Your most expensive sessions"), "",
           "| Share | Cost | Session | Started | Project | Size |", "|---|---|---|---|---|---|"]  # fmt: skip
    for row in rows[:3]:
        names.setdefault(row.project, f"project {chr(65 + len(names) % 26)}")
        project = names[row.project] if r.redact else row.project[:18]
        when = dt.datetime.fromtimestamp(row.start).strftime("%a %H:%M")
        out.append(
            f"| {100 * row.cost / total:.0f}% | {usd(row.cost)} | `{row.short}` | {when} | "
            f"{esc(project)} | {_n(row.prompts, 'prompt')}, {_n(row.calls, 'model call')}, "
            f"up to {_k(row.peak)} context |"
        )
    out += ["", f"See one session: `{surface.current().doctor} --session {rows[0].short}`"]
    return out
