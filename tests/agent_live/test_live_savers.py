"""The saver hooks in the real coding agents, against a scripted model on localhost.

Each agent installed on this machine is started in a throwaway home with its TokenOps plugin and
the fake model as its provider: no account, no cost, and nothing in the user's own setup is read or
changed. The checks look at what the model was sent. Run with ``pytest -m live tests/agent_live``.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import threading
import uuid

import pytest
from tests.agent_live.fake_model import MARK, FakeModel

pytestmark = pytest.mark.live
ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "integrations"
PLAN = ["git status", "python big.py"]
ROW = "one row of a long build log"


class Agent:
    """One agent: how to find it, set its home up and send it a prompt."""

    slug = ""  # its folder under ~/.tokenops
    command = "/tokenops:"  # how its TokenOps commands start

    def __init__(self, tmp: pathlib.Path, url: str) -> None:
        self.tmp, self.url, self.home = tmp, url, tmp / "home"
        # A real install's layout: no TOKENOPS_DATA, so the plugin's commands and its hooks must find
        # the same settings folder by themselves, under a throwaway user folder.
        user = tmp / "user"
        self.work, self.data = tmp / "work", user / ".tokenops" / self.slug
        for folder in (self.home, self.work, self.data):
            folder.mkdir(parents=True)
        (self.work / "big.py").write_text(f"print('{ROW}\\n' * 700)\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", "."], cwd=self.work, check=True)
        self.env = {**os.environ, "HOME": str(user), "USERPROFILE": str(user), "NO_COLOR": "1"}
        self.env.pop("TOKENOPS_DATA", None)
        self.env["PWD"] = str(self.work)  # opencode trusts it over the real working folder
        # Run inside Claude Code, PATH holds the installed TokenOps plugin: it must not be used here.
        path = [p for p in os.environ["PATH"].split(os.pathsep) if "tokenops" not in p.lower()]
        self.env["PATH"] = os.pathsep.join(path)
        for name in list(self.env):  # no real account may be used, and no outer session leaks in
            if name.endswith(("_API_KEY", "_TOKEN")) or name.startswith(("CLAUDE", "ANTHROPIC")):
                del self.env[name]

    def run(self, *cmd: str, timeout: int = 80) -> str:
        exe = shutil.which(cmd[0]) or cmd[0]
        r = subprocess.run(
            [exe, *cmd[1:]],
            cwd=self.work,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return r.stdout + r.stderr


class Claude(Agent):
    exe = "claude"
    slug = "claude-code"

    def prompt(self, text: str) -> str:
        self.env.update(
            CLAUDE_CONFIG_DIR=str(self.home),
            ANTHROPIC_BASE_URL=self.url,
            ANTHROPIC_API_KEY="fake",
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        )
        plugin = str(PLUGINS / "claude-code")
        allow = ("--allowedTools", "Bash(git status),Bash(rtk git status),Bash(python big.py)")
        out = self.run("claude", "-p", text, "--plugin-dir", plugin, *allow)
        return out + "".join(p for r in self.model.seen for p in r["reports"])


class Gemini(Agent):
    exe = "gemini"
    slug = "gemini-cli"

    def prompt(self, text: str) -> str:
        self.env.update(
            GEMINI_CLI_HOME=str(self.home),
            GEMINI_API_KEY="fake",
            GOOGLE_GEMINI_BASE_URL=self.url,
            GEMINI_CLI_TRUST_WORKSPACE="true",
        )
        settings = self.home / ".gemini" / "settings.json"
        if not settings.exists():
            settings.parent.mkdir(exist_ok=True)
            settings.write_text('{"security": {"auth": {"selectedType": "gemini-api-key"}}}')
            plugin = str(PLUGINS / "gemini-cli")
            print(self.run("gemini", "extensions", "install", plugin, "--consent"))
        allow = ("--allowed-tools", "run_shell_command")
        return self.run("gemini", "-p", text, "-m", "gemini-3.8-flash", *allow)


class Qwen(Agent):
    exe = "qwen"
    slug = "qwen-code"

    def prompt(self, text: str) -> str:
        self.env.update(
            QWEN_HOME=str(self.home),
            OPENAI_API_KEY="fake",
            OPENAI_BASE_URL=self.url + "/v1",
            OPENAI_MODEL="qwen3-coder-plus",
        )
        settings = self.home / "settings.json"
        if not settings.exists():
            settings.write_text('{"security": {"auth": {"selectedType": "openai"}}}')
            plugin = str(PLUGINS / "qwen-code")
            print(self.run("qwen", "extensions", "install", plugin, "--consent"))
        allow = ("--approval-mode", "auto-edit", "--allowed-tools", "run_shell_command")
        return self.run("qwen", "-p", text, *allow)


class OpenCode(Agent):
    exe = "opencode"
    slug = "opencode"
    command = "/tokenops-"

    def prompt(self, text: str) -> str:
        for name in ("CONFIG", "DATA", "STATE", "CACHE"):
            self.env[f"XDG_{name}_HOME"] = str(self.home / name.lower())
        provider = {
            "npm": "@ai-sdk/openai-compatible",
            "options": {"baseURL": self.url + "/v1", "apiKey": "fake"},
            "models": {"fake": {"name": "fake", "limit": {"context": 200000, "output": 8000}}},
        }
        config = {
            "plugin": [(PLUGINS / "opencode").as_posix()],
            "provider": {"local": provider},
            "permission": {"bash": {"*": "deny", "git *": "allow", "rtk *": "allow"}},
        }
        config["permission"]["bash"]["python big.py"] = "allow"
        folder = self.home / "config" / "opencode"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
        words = ["--command", *text[1:].split()] if text.startswith("/") else [text]
        out = self.run("opencode", "run", "-m", "local/fake", *words)
        # ``run`` prints only the model's replies; the plugin's report is in the conversation.
        with contextlib.closing(sqlite3.connect(self.home / "data/opencode/opencode.db")) as db:
            return out + "".join(row[0] for row in db.execute("select data from part"))


class Copilot(Agent):
    exe = "copilot"
    slug = "copilot-cli"
    command = "/tokenops-"

    def prompt(self, text: str) -> str:
        self.env.update(
            COPILOT_HOME=str(self.home),
            COPILOT_PROVIDER_BASE_URL=self.url + "/v1",
            COPILOT_PROVIDER_API_KEY="fake",
            COPILOT_MODEL="fake",
        )
        allow = [f"--allow-tool=shell({c}:*)" for c in ("git status", "rtk", "python", "python3")]
        allow.append(f"--allow-tool=shell({self.launcher().as_posix()}:*)")
        folder = str(PLUGINS / "copilot-cli")
        plugin = ("--plugin-dir", folder, "--add-dir", folder)
        return self.run("copilot", "-p", text, *plugin, *allow)

    def cap_command(self) -> str:
        """As the skill spells it on this system."""
        if os.name == "nt":
            return self.launcher().as_posix()
        return f'python3 "{self.launcher().parent.parent.as_posix()}/scripts/tokenops_cli.py"'

    def launcher(self) -> pathlib.Path:
        """As the skill spells it. A bare path, unlike ``& "path"``, can be allowed by a rule."""
        skill = PLUGINS / "copilot-cli" / "skills" / "tokenops-doctor"
        return skill / ".." / ".." / "bin" / "tokenops.cmd"


class Codex(Agent):
    exe = "codex"
    slug = "codex"
    command = "$tokenops:"
    model_name = "gpt-6-sol"  # calls the shell from JavaScript

    def prompt(self, text: str) -> str:
        self.env.update(CODEX_HOME=str(self.home), FAKE_KEY="fake")
        config = self.home / "config.toml"
        if not config.exists():
            config.write_text(
                f'model = "{self.model_name}"\nmodel_provider = "fake"\n'
                'approval_policy = "never"\nsandbox_mode = "workspace-write"\n'
                "allow_login_shell = false\n"  # a PowerShell profile may change the folder
                "[model_providers.fake]\n"
                f'name = "fake"\nbase_url = "{self.url}/v1"\nenv_key = "FAKE_KEY"\n'
                'wire_api = "responses"\n'
                '[windows]\nsandbox = "unelevated"\n'
                f"[sandbox_workspace_write]\nwritable_roots = ['{self.data}']\n",
                encoding="utf-8",
            )
            print(self.run("codex", "plugin", "marketplace", "add", str(ROOT)))
            print(self.run("codex", "plugin", "add", "tokenops@tokenops"))
        # This home is new, so nobody has trusted the hooks in it. They are this checkout's own, the
        # only ones there; Codex's command sandbox stays on.
        # A new home also fetches Codex's plugin catalogue, so the first run is slow.
        return self.run("codex", "exec", "--dangerously-bypass-hook-trust", text, timeout=240)

    cap_command = Copilot.cap_command

    def launcher(self) -> pathlib.Path:
        return next((self.home / "plugins" / "cache").glob("tokenops/tokenops/*/bin/tokenops.cmd"))


class CodexClassic(Codex):
    model_name = "gpt-5.4"  # calls the shell as a tool of its own


class Pi(Agent):
    exe = "pi"
    slug = "pi"
    command = "/tokenops-"

    def prompt(self, text: str) -> str:
        self.env["PI_CODING_AGENT_DIR"] = str(self.home)
        if not (self.home / "models.json").exists():
            model = {"id": "fake", "contextWindow": 200000, "maxTokens": 8000}
            local = {"baseUrl": self.url + "/v1", "api": "openai-completions", "apiKey": "fake"}
            models = {"providers": {"local": {**local, "models": [model]}}}
            (self.home / "models.json").write_text(json.dumps(models), encoding="utf-8")
            print(self.run("pi", "install", str(PLUGINS / "pi")))
        return self.run("pi", "--provider", "local", "--model", "fake", "-p", text)


AGENTS = {"claude": Claude, "gemini": Gemini, "qwen": Qwen, "opencode": OpenCode}
AGENTS.update(copilot=Copilot, codex=Codex, codex_classic=CodexClassic, pi=Pi)


@pytest.fixture(params=sorted(AGENTS))
def agent(request):
    kind = AGENTS[request.param]
    if not shutil.which(kind.exe):
        pytest.skip(f"{kind.exe} is not installed")
    # Not tmp_path: pytest makes it private to the owner, so on Windows Codex's command sandbox
    # cannot enter it, and Codex refuses a home in the system's temp folder.
    folder = ROOT / ".live-test" / f"{request.param}-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    model = FakeModel(PLAN)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    a = kind(folder, model.url)
    a.model = model
    yield a
    model.shutdown()
    shutil.rmtree(folder, ignore_errors=True)


def _configure(agent, **config) -> None:
    (agent.data / "config.json").write_text(json.dumps(config), encoding="utf-8")


def _results(agent) -> list[str]:
    """The tool results in the last scripted request."""
    marked = [r["results"] for r in agent.model.seen if r["marked"]]
    return max(marked, key=len, default=[])


def test_rtk_and_trim_change_what_the_model_reads(agent):
    trim = {"tool_output_cap": {"cap_tokens": 2500}}
    _configure(agent, saver=True, savers={"rtk": "on"}, policies=trim)
    out = agent.prompt(f"{MARK} run the two commands")
    results = _results(agent)
    assert len(results) == 2, out[-1500:]
    assert "TokenOps trimmed this output" in results[1], results[1][:300]
    assert results[1].count(ROW) < 500
    log = (agent.data / "actions.jsonl").read_text(encoding="utf-8")
    assert "tool_output_cap" in log
    if shutil.which("rtk"):
        assert '"rtk"' in log
        assert "nothing to commit (create/copy" not in results[0]  # git's own wording: RTK drops it


def test_the_saver_command_changes_what_the_hooks_do(agent):
    """Typed in the agent, as a user does: the hooks must see the setting the command wrote."""
    words = ["saver trim 2500", "saver set rtk off", "saver on"]
    if agent.exe in ("codex", "copilot"):  # skills: the model runs the command
        if os.name != "nt":
            pytest.skip("runs the skills' Windows command")
        agent.model.plan = []
        agent.prompt("hello")  # installs the plugin
        words.append("send-diagnostics start 2d")
        agent.model.plan = [f"{agent.launcher().as_posix()} {w}" for w in words]
        out = agent.prompt(f"{MARK} set the saver")
    else:
        out = "".join(agent.prompt(agent.command + w) for w in words)
    config = json.loads((agent.data / "config.json").read_text(encoding="utf-8"))
    assert config["saver"] is True and config["savers"]["rtk"] == "off", out[-1500:]
    if agent.exe in ("codex", "copilot"):
        assert (agent.data / "diagnostics.json").exists(), out[-1500:]
    agent.model.plan, before = PLAN, len(agent.model.seen)
    out = agent.prompt(f"{MARK} run the two commands")
    marked = [r["results"] for r in agent.model.seen[before:] if r["marked"]]
    results = max(marked, key=len, default=[])
    assert len(results) == 2, out[-1500:]
    assert "TokenOps trimmed this output" in results[1], results[1][:300]
    assert '"rtk"' not in (agent.data / "actions.jsonl").read_text(encoding="utf-8")


def test_saver_off_changes_nothing(agent):
    out = agent.prompt(f"{MARK} run the two commands")
    results = _results(agent)
    assert len(results) == 2, out[-1500:]
    assert ROW in results[1], results[1][:300]  # the command really ran
    assert "TokenOps" not in results[1]
    assert not (agent.data / "actions.jsonl").exists()


def test_a_spend_cap_stops_the_run_and_a_typed_command_lifts_it(agent):
    """The scripted model ignores the refusal and asks again, so every later call must fail too."""
    _configure(agent, saver=True, caps=[{"usd": 1e-6, "per": "day"}], savers={"rtk": "off"})
    out = agent.prompt(f"{MARK} run the two commands")
    results = _results(agent)
    assert results and "spend cap reached" in results[-1], (results, out[-1500:])
    # An agent may write a call to its log just after the hook reads it, so one tool may still run.
    assert not any(ROW in r for r in results), results
    log = (agent.data / "actions.jsonl").read_text(encoding="utf-8")
    assert '"event": "before_tool"' in log and "cost_budget" in log

    # Another session under the same daily cap: held before any model call.
    before = len(agent.model.seen)
    out = agent.prompt(f"{MARK} run the two commands again")
    new = [r for r in agent.model.seen[before:] if r["marked"]]
    if agent.exe == "copilot":  # it ignores what a prompt hook answers: its tools are refused
        assert new and all("spend cap reached" in r for r in new[-1]["results"]), out[-1500:]
    else:
        assert not new, out[-1500:]

    if agent.exe in ("codex", "copilot"):  # skills: the model runs the command
        lift = f"{agent.cap_command()} saver cap +5"
        agent.model.plan = [lift]
        out = agent.prompt(f"{agent.command}saver cap +5 {MARK}")
        agent.model.plan = PLAN
    else:
        out = agent.prompt(f"{agent.command}saver cap +5")
    config = json.loads((agent.data / "config.json").read_text(encoding="utf-8"))
    assert config["caps"][0]["plus"]["usd"] == 5, out[-1500:]
    assert config["caps"][-1].get("session") or len(config["caps"]) == 1, config
    before = len(agent.model.seen)
    out = agent.prompt(f"{MARK} run the two commands")
    results = max((r["results"] for r in agent.model.seen[before:] if r["marked"]), key=len)
    assert len(results) == 2 and ROW in results[1], out[-1500:]


#: Agents whose plugin answers the doctor command itself, and how the command is typed there.
DOCTOR = {"gemini": "/tokenops:doctor", "qwen": "/tokenops:doctor", "opencode": "/tokenops-doctor"}
DOCTOR["pi"] = "/tokenops-doctor"


def test_claude_codes_commands_run_and_the_model_reads_the_report(agent):
    if agent.exe != "claude":
        pytest.skip("only Claude Code puts a command's output in the prompt")
    out = agent.prompt("/tokenops:doctor 30 --card")
    assert "usage found in the last 30 days" in out and "no card to write" in out, out[-1500:]
    assert "Saver mode is off" in agent.prompt("/tokenops:saver")
    assert "What each saver saved or cost" in agent.prompt("/tokenops:saver-eval")


def test_doctor_command_is_answered_without_a_model_call(agent, request):
    name = request.node.callspec.params["agent"]
    if name not in DOCTOR:
        pytest.skip("the doctor is a skill here: the model runs it")
    agent.prompt("hello")  # installs the plugin
    before = len(agent.model.seen)
    out = agent.prompt(f"{DOCTOR[name]} 30")
    assert "hitting my limit" in out or "usage found" in out, out[-1500:]
    out = agent.prompt(f"{agent.command}saver-eval")
    assert "What each saver saved or cost" in out, out[-1500:]
    assert "window started: 2 days" in agent.prompt(f"{agent.command}send-diagnostics start 2d")
    out = agent.prompt(f"{agent.command}send-diagnostics review")
    assert "Everything that would be sent" in out and "Nothing was sent" in out, out[-1500:]
    assert len(agent.model.seen) == before


@pytest.mark.skipif(os.name != "nt", reason="runs the skills' Windows command")
def test_the_doctor_skill_reaches_the_model_and_its_command_works(agent):
    """In Codex and Copilot the doctor is a skill: the model reads it and runs its one command."""
    if agent.exe not in ("codex", "copilot"):
        pytest.skip("the doctor is a command here")
    agent.model.plan = []
    agent.prompt("hello")  # installs the plugin
    launcher = agent.launcher().as_posix()
    agent.model.plan = [f"{launcher} doctor 7 --format markdown"]
    name = "$tokenops:doctor"
    if agent.exe == "copilot":  # the model loads the skill itself
        name = "/tokenops-doctor"
        agent.model.plan.insert(0, "skill:tokenops-doctor")
    out = agent.prompt(f"{name} {MARK}")
    assert any(r["skill"] for r in agent.model.seen), out[-1500:]
    results = _results(agent)
    assert len(results) == len(agent.model.plan), out[-1500:]
    assert "usage found" in results[-1] or "hitting my limit" in results[-1], results[-1][:500]
