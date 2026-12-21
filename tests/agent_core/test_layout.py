"""Shared doctor core: the report's layout for terminals (ANSI, plain) and chat panels (Markdown)."""

from __future__ import annotations

import pathlib
import sys
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import calls, cli, doctor, layout, surface  # noqa: E402

MODEL = "claude-opus-5-5"
SECRET = "fix *acme* | <b>billing</b> in `/home/me/acme`"


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))
    yield
    surface.use(surface.CLAUDE_CODE)


def _usage(read: int, write: int, out: int = 400) -> dict:
    return {
        "input_tokens": 5,
        "output_tokens": out,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "cache_creation": {"ephemeral_5m_input_tokens": write, "ephemeral_1h_input_tokens": 0},
    }


def _diag(gap: float = 10) -> doctor.Diagnosis:
    """Two sessions; with a long ``gap`` the second prompt comes back to an expired cache."""
    prompts = []
    for i, name in enumerate(("aaaa-1111", "bbbb-2222")):
        p = calls.Prompt(1_000.0 + i, SECRET if i == 0 else "and the tests", "acme-api", name)
        ctx, t = 60_000, 1_000.0 + i * 5_000
        for j in range(20):
            t += gap if j == 0 and i else 10
            usage = _usage(0, ctx) if j == 0 else _usage(ctx, 2_000)
            p.calls.append(calls.new_call(t, MODEL, usage, gap if j == 0 and i else 10))
            ctx += 2_000
        prompts.append(p)
    worst, ranked = calls.rank(prompts, 0)
    return doctor.build(7, worst, ranked, tool_chars=10_000, rtk_chars=6_000)


def _order(text: str, *parts: str) -> list[int]:
    return [text.index(p) for p in parts]


@pytest.mark.parametrize("fmt", ["text", "markdown"])
def test_the_answer_comes_before_the_details(fmt):
    text = doctor.render(_diag(), fmt=fmt)
    first = "Do this first"
    where = _order(text, "of your Claude usage went to", first, "most expensive prompt",
                   "Where your usage goes", "Report an issue")  # fmt: skip
    assert where == sorted(where)
    assert text.count(first) == 1


def test_breaks_lead_when_they_are_a_large_share():
    d = _diag(gap=3_600)
    text = doctor.render(d)
    assert "of your Claude usage went to the first message after a break" in text
    assert "the cache had expired" in text
    assert d.rebuys == 1


def test_terminal_colour_only_when_asked_and_ascii_when_the_console_needs_it():
    d = _diag()
    assert "\033[" not in doctor.render(d)
    coloured = doctor.render(d, color=True)
    assert "\033[1;3" in coloured and "\033]8;;https://github.com/" in coloured  # OSC 8 link
    doctor.render(d, ascii_only=True).encode("ascii")
    doctor.render(d, color=True, ascii_only=True).encode("ascii")
    for width in (64, 88, 100):
        box = [ln for ln in doctor.render(d, width=width).splitlines() if ln and ln[0] in "╭│╰"]
        assert {len(ln) for ln in box} == {width}


def test_markdown_has_no_ansi_and_escapes_what_came_from_the_log():
    text = doctor.render(_diag(), fmt="markdown")
    assert "\033" not in text and "```" not in text
    assert text.startswith("### ")
    assert "\\*acme\\*" in text and "\\|" in text and "\\<b\\>" in text
    assert "*acme*" not in text.replace("\\*acme\\*", "")
    assert "[Report an issue](https://github.com/theagentplane/tokenops/issues/new?" in text
    assert "`/clear`" in text  # commands are inline code


def test_redacted_report_hides_prompts_and_projects_in_both_formats():
    for fmt in ("text", "markdown"):
        text = doctor.render(_diag(), redact=True, fmt=fmt)
        assert "acme" not in text and "billing" not in text and "project A" in text


def test_issue_link_carries_only_the_agent_version_and_os():
    surface.use(surface.Surface("Codex", "GPT", "codex", "gpt-6"))
    url = urlparse(layout.issue_url("1.2.3"))
    query = parse_qs(url.query)
    assert url.netloc == "github.com" and url.path == "/theagentplane/tokenops/issues/new"
    assert set(query) == {"template", "agent", "version", "os"}
    assert query["template"] == ["doctor_report.yml"] and query["agent"] == ["Codex"]
    form = ROOT / ".github" / "ISSUE_TEMPLATE" / "doctor_report.yml"
    for field in ("agent", "version", "os"):
        assert f"id: {field}\n" in form.read_text(encoding="utf-8")


def test_no_usage_says_so_in_every_format():
    empty = doctor.build(7, [], [])
    for fmt in ("text", "markdown"):
        assert doctor.render(empty, fmt=fmt) == "No Claude Code usage found in the last 7 days."


class _Out:
    def __init__(self, tty: bool):
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


@pytest.mark.parametrize(
    "fmt, color, tty, no_color, in_plugin, report, want",
    [
        ("markdown", "auto", True, "", True, "text", "markdown"),  # asked for: always wins
        ("auto", "never", True, "", True, "markdown", "text"),  # the older flag
        ("auto", "always", False, "", True, "markdown", "ansi"),
        ("auto", "auto", True, "", True, "markdown", "ansi"),  # a terminal
        ("auto", "auto", True, "1", True, "markdown", "text"),  # NO_COLOR
        ("auto", "auto", False, "", True, "markdown", "markdown"),  # a chat agent's shell
        ("auto", "auto", False, "", True, "text", "text"),  # a hook shows it as it is
        ("auto", "auto", False, "", False, "markdown", "text"),  # uvx tokenops into a pipe
    ],
)
def test_the_format_follows_where_the_report_is_shown(
    monkeypatch, fmt, color, tty, no_color, in_plugin, report, want
):
    monkeypatch.setattr(sys, "stdout", _Out(tty))
    monkeypatch.setenv("NO_COLOR", no_color) if no_color else monkeypatch.delenv(
        "NO_COLOR", raising=False
    )
    surface.use(surface.Surface("X", "M", "x", "m", report=report))
    assert cli.report_format(fmt, color, in_plugin) == want


def test_every_plugin_asks_for_the_format_its_agent_shows():
    chat = {
        "claude-code/commands/doctor.md",
        "codex/skills/doctor/SKILL.md",
        "copilot-cli/skills/tokenops-doctor/SKILL.md",
        "cursor/skills/tokenops-doctor/SKILL.md",
    }
    for rel in chat:
        text = (ROOT / "integrations" / rel).read_text(encoding="utf-8")
        assert "--format markdown" in text and "--color never" not in text, rel
        assert "inside a code block" not in text, rel
    js = ROOT / "integrations"
    assert '["--format", "markdown"]' in (js / "opencode" / "index.js").read_text(encoding="utf-8")
    assert '["--format", "text"]' in (js / "pi" / "index.js").read_text(encoding="utf-8")


def test_a_minor_finding_is_never_the_change_to_make_first():
    d = _diag()
    r = doctor.report(d)
    r.fixes = [layout.Fix("Output is 3% of your usage. Not worth installing.", layout.LOW)]
    for text in (layout.text(r), layout.markdown(r)):
        assert "Do this first" not in text and "Nothing to change first" in text
        assert "1. " in text and "Smaller findings" in text
    ranked = doctor.report(d).fixes
    assert ranked[0].level != layout.LOW  # big findings come before minor ones


def test_a_generic_model_name_reads_as_the_agent():
    surface.use(surface.Surface("opencode", "your model", "opencode", "m", clear="/new"))
    assert "of your opencode usage went to" in doctor.render(_diag())
    surface.use(surface.Surface("Cursor", "the model", "cursor", "m", clear="a new chat"))
    text = doctor.render(_diag(), fmt="markdown")
    assert "of your Cursor usage went to" in text and "`a new chat`" not in text


def test_a_large_cause_without_a_check_still_gets_advice():
    d = _diag()
    c = d.cost
    total = c["cost_usd"]
    c.update(cost_cache_read=0.05 * total, cost_output=0.1 * total, cost_cache_write=0.85 * total)
    c.update(cost_input=0.0)
    d.tool_chars = 0
    d.overhead_usd = 0.0
    text = doctor.render(d)
    assert "85% of your Claude usage went to caching new context" in text
    assert "Do this first: 85% is big files and tool output" in text
    assert "Nothing to change first" not in text


def test_the_weightiest_finding_comes_first():
    d = _diag(gap=3_600)  # breaks lead the headline, but re-reading is the larger share
    r = doctor.report(d)
    order = {layout.HIGH: 0, layout.MID: 1, layout.LOW: 2}
    assert [order[f.level] for f in r.fixes] == sorted(order[f.level] for f in r.fixes)


def test_plain_has_no_box_columns_or_bars_for_proportional_fonts():
    text = doctor.render(_diag(), fmt="plain")
    assert not any(ch in text for ch in "╭│╰█░")
    assert "   " not in text.replace("\n   ", "\n")  # no runs of spaces used to align columns
    where = _order(text, "of your Claude usage went to", "Do this first", "Details",
                   "Report an issue", "Join us on Slack")  # fmt: skip
    assert where == sorted(where)
    doctor.render(_diag(), fmt="plain", ascii_only=True).encode("ascii")


def test_antigravity_gets_the_plain_layout_and_unicode_in_a_hook(monkeypatch):
    import io

    src = ROOT / "integrations" / "antigravity" / "scripts" / "tokenops_agy" / "__init__.py"
    assert 'report="plain"' in src.read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert sys.stdout.encoding is None  # what cli reads: in memory, so Unicode is fine


def test_codex_markdown_has_no_headings_or_html_and_other_agents_keep_theirs():
    """The Codex CLI shows a heading's ``###`` and ``<br>`` raw (card b34); only Codex changes."""
    d = _diag()
    keep = doctor.render(d, fmt="markdown")
    assert keep.startswith("### ") and "#### Where your usage goes" in keep and "<br>" in keep
    assert "#### Your most expensive sessions" in keep
    surface.use(surface.Surface("Codex", "Codex", "codex", "gpt-6", md_headings=False))
    text = doctor.render(d, fmt="markdown")
    assert not [ln for ln in text.splitlines() if ln.lstrip().startswith("#")]
    assert "<br" not in text.lower()
    assert "**Where your usage goes**" in text and "**Your most expensive sessions**" in text
    codex = ROOT / "integrations" / "codex" / "scripts" / "tokenops_codex" / "__init__.py"
    assert "md_headings=False" in codex.read_text(encoding="utf-8")
    plugins = (ROOT / "integrations").glob("*/scripts/tokenops_*/__init__.py")
    others = [p for p in plugins if p != codex and "md_headings" in p.read_text(encoding="utf-8")]
    assert not others  # every other agent keeps headings and <br>
