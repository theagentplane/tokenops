"""The shareable summary: one sentence, and a small SVG picture of it.

Everything here is built from totals and fixed wording: the agent's name, the number of days, what
saver mode saved, and each cause's share of usage. No prompt, project, path, model or session id
can reach it, so a user can post it as it is.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import TYPE_CHECKING

from . import settings, surface

if TYPE_CHECKING:
    from .doctor import Diagnosis

URL = "github.com/theagentplane/tokenops"
MIN_USD = 0.01  # below a cent there is no saving to talk about
CAUSES = {
    "CACHE EXPIRED": "the first message after a break",
    "HUGE CONTEXT": "very long conversations",
    "LONG LOOP": "many calls for one prompt",
    "BIG NEW INPUT": "big files and tool output",
    "LONG REPLY": "long replies",
}


def has_saving(d: Diagnosis) -> bool:
    return (d.saved or {}).get("usd", 0.0) >= MIN_USD


def _period(days: int) -> str:
    return "this week" if days == 7 else "today" if days == 1 else f"in the last {days} days"


def causes(d: Diagnosis) -> list[tuple[str, float]]:
    """Each cause's share of usage, largest first."""
    total = sum(p.cost for p in d.prompts)
    shares: dict[str, float] = {}
    for p in d.prompts:
        if p.cause in CAUSES and total > 0:
            shares[p.cause] = shares.get(p.cause, 0.0) + p.cost / total
    return sorted(((CAUSES[c], s) for c, s in shares.items()), key=lambda x: -x[1])


def headline(d: Diagnosis) -> str:
    name = surface.current().name
    if has_saving(d):
        return f"TokenOps saved me about ${d.saved['usd']:,.2f} in {name} {_period(d.days)}."
    return f"TokenOps showed me where my {name} usage goes."


def top_cause(d: Diagnosis) -> str:
    found = causes(d)
    return f"My top cost: {found[0][0]} ({100 * found[0][1]:.0f}% of usage)." if found else ""


def svg(d: Diagnosis) -> str:
    """A 640x320 card: the headline, up to three causes as bars, and where to get TokenOps."""
    title = headline(d)
    size = min(21.0, 576 / (0.52 * len(title)))  # a bold letter is about half its size wide
    style = 'font-family="Segoe UI, Helvetica, Arial, sans-serif"'
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="320" {style}>',
        '<rect width="640" height="320" rx="16" fill="#0f172a"/>',
        f'<text x="32" y="56" font-size="{size:.1f}" font-weight="700" fill="#f8fafc">'
        f"{escape(title)}</text>",
        f'<text x="32" y="92" font-size="15" fill="#94a3b8">Where my usage went '
        f"{escape(_period(d.days))}</text>",
    ]
    for i, (name, share) in enumerate(causes(d)[:3]):
        y = 124 + i * 48
        out += [
            f'<text x="32" y="{y}" font-size="15" fill="#e2e8f0">{escape(name)}</text>',
            f'<text x="608" y="{y}" font-size="15" text-anchor="end" fill="#e2e8f0">'
            f"{100 * share:.0f}%</text>",
            f'<rect x="32" y="{y + 8}" width="576" height="10" rx="5" fill="#1e293b"/>',
            f'<rect x="32" y="{y + 8}" width="{max(10, 576 * share):.0f}" height="10" rx="5" '
            'fill="#38bdf8"/>',
        ]
    out += [
        f'<text x="32" y="292" font-size="14" fill="#94a3b8">What eats yours? {URL}</text>',
        "</svg>",
    ]
    return "\n".join(out) + "\n"


def write(d: Diagnosis, target: str = "") -> str:
    """Write the card and say where; the default is the data folder."""
    if d.cost["cost_usd"] <= 0:
        return "No usage found, so there is no card to write."
    try:
        path = Path(target).expanduser() if target else settings.data_dir() / "card.svg"
        path.write_text(svg(d), encoding="utf-8")
    except OSError as e:
        return f"Could not write the card: {e}"
    return f"  Card written to {path}"
