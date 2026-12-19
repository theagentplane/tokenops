<div align="center">

# TokenOps

**In our demo, a runaway agent is stopped after `65%` less spend: one budget for the whole run, checked before every model call.**<br>
<sub>The <a href="src/tokenops/demo.py">demo</a> is a scripted agent that would spend $5.80 and is stopped at $2.03. Try it: <code>python -m tokenops.demo</code></sub><br>
<sub>Toward token governance as a first-class discipline, not an afterthought.</sub>

[![PyPI](https://img.shields.io/pypi/v/agent-tokenops.svg)](https://pypi.org/project/agent-tokenops/)
[![Downloads](https://img.shields.io/pepy/dt/agent-tokenops)](https://pepy.tech/project/agent-tokenops)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE.txt)
[![GitHub stars](https://img.shields.io/github/stars/theagentplane/tokenops?style=social)](https://github.com/theagentplane/tokenops/stargazers)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/company/the-agent-plane/)
[![GitHub Discussions](https://img.shields.io/badge/Discussions-24292f?logo=github&logoColor=white)](https://github.com/theagentplane/tokenops/discussions)

[![Featured by Microsoft Developer](https://img.shields.io/badge/Featured-Microsoft%20Developer-5E5E5E)](https://www.linkedin.com/posts/microsoft-developers_who-spent-all-the-tokens-tokenops-gives-activity-7499191980715982848-224b)
[![Featured by Command Line](https://img.shields.io/badge/Featured-Command%20Line-5E5E5E)](https://commandline.microsoft.com/tokenops-real-time-run-scoped-cost-control-ai-agents/)
[![Featured by AI Engineer World's Fair](https://img.shields.io/badge/Featured-AI%20Engineer%20World's%20Fair-FF0000?logo=youtube&logoColor=white)](https://www.youtube.com/watch?v=GJX19pNhmSw)

<sub>Built by <b><a href="https://www.linkedin.com/in/susheemkoul/">Susheem Koul</a></b> and <b><a href="https://www.linkedin.com/in/tisha-chawla/">Tisha Chawla</a></b></sub>

<table><tr><td>

<img src="https://raw.githubusercontent.com/theagentplane/tokenops/main/docs/assets/devto-cover.png" alt="TokenOps: one budget for one whole agent run, governed before every model call. In the built-in demo, $2.03 spent instead of $5.80, because the run was stopped at its budget" width="720" />

</td></tr></table>

<sub><i>See it stop a run mid-budget in the <a href="#-quickstart">Quickstart</a> below.</i></sub>

<br>

[Core features](#-core-features) · [Quickstart](#-quickstart) · [Quickdeploy](#-quickdeploy) · [How it compares](#-how-tokenops-compares) · [Policies](docs/policies/) · [Support](#-support) · [Contributing](#-open-to-contribution)

</div>

> ### 🙌 Open to contribution
>
> Token spend deserves the same first-class attention as compute or latency, and
> we are growing the community working on that. Policies, actuators, and the
> shared ledger are all open to extension. See
> **[CONTRIBUTING.md](CONTRIBUTING.md)** to get started.

## ✨ Core features

An AI agent's workflow can run up cost fast: dozens of small, individually
cheap steps that quietly add up to a surprisingly large bill. TokenOps sets
a single budget for the whole workflow and enforces it before every step,
so spending never gets away from you.

<img src="docs/assets/core-features.svg" alt="TokenOps core features: enforced pre-call, run-scoped budget, shared across processes, steers not just stops, tool calls count too, ten policies included" width="850" />

Ten policies ship configured in [`docs/policies/`](docs/policies/), and you can
add your own.

## 🚀 Quickstart

Requires Python 3.10+. Zero-setup taste: `python -m tokenops.demo` runs a governed
agent in process, no server and no keys. For your own agent in one process, pass a
governance config; to share one budget across processes, point every agent at a
control plane (see [Quickdeploy](#-quickdeploy) below):

### 1. Put it in your agent

> [!TIP]
> **Recommended.** Your coding assistant reads
> [`SKILL.md`](.claude/skills/integrate-tokenops/SKILL.md), wires the one
> enforcement point into your agent, and tells you what to check.

In **Claude Code**, from a clone:

```
/integrate-tokenops
```

Anywhere else (Cursor, Copilot, ...), paste this:

> Integrate TokenOps into this agent, following
> https://github.com/theagentplane/tokenops/blob/main/.claude/skills/integrate-tokenops/SKILL.md

<details>
<summary><b>Manual</b>, about ten lines</summary>

Wrap your model call once, then hand the wrapped version to your agent.

```python
from tokenops import tokenops_run
from tokenops.capabilities import wrap_complete
from tokenops.framework import Halt
from tokenops.providers import complete

GOVERNANCE = {"governance": {
    "budgets": [{"id": "run_llm_cap", "limit_micros": 2_000_000, "dimension": "trace"}],
    "policies": {"cost_budget": {"budget": "run_llm_cap"},
                 "pre_call_worst_case": {"budget": "run_llm_cap"}},
}}

with tokenops_run(config=GOVERNANCE, service="my-agent", intent="research",
                  provider="openai", model="gpt-4o") as bound:
    governed = wrap_complete(
        bound.governor, bound.controls, bound.attr,
        provider="openai", model="gpt-4o",
        dispatch=complete, service="my-agent",
    )
    try:
        agent.run(..., complete_fn=governed)   # <-- pass `governed`, not `complete`
    except Halt as stopped:
        print(f"run stopped: {stopped}")
```

Pass `governed` to your agent instead of `complete`; nothing else changes.
`wrap_complete` checks the budget before each call and raises `Halt` when the
run is out. With a control plane, replace `config=GOVERNANCE` with
`client=ControlPlaneClient.from_env()` (`from tokenops.repositories import
ControlPlaneClient`); the budget then lives in the plane and is shared across processes.

</details>

### 2. When you need more

| You want to | Go to |
|---|---|
| Change the budget | [Set the budget](.claude/skills/integrate-tokenops/SKILL.md#set-the-budget) |
| One budget across several agent processes | [Shared plane](.claude/skills/integrate-tokenops/SKILL.md#tier-2--several-processes-one-budget) |
| FastAPI or A2A services | [Instrumented app](.claude/skills/integrate-tokenops/SKILL.md#tier-3--fastapi--a2a) |
| Something other than stopping | [The ten policies](docs/policies/) |
| Cost per agent in a dashboard | [Quickdeploy](#-quickdeploy) |
| Coming from 0.4 | [Migration](docs/migration-0.4-to-1.0.md) |
| Everything else | [Onboarding guide](docs/guides/onboarding.md) |

### 3. See it in action

<table><tr><td>

<a href="https://github.com/theagentplane/tokenops/raw/main/examples/demo-assets/videos/02_governance_on_budget_cap.webm">
<img src="https://raw.githubusercontent.com/theagentplane/tokenops/main/examples/demo-assets/videos/02_governance_on_budget_cap.gif" alt="TokenOps demo: the same task run twice - ungoverned, it completes over budget; governed, TokenOps halts it within the cap - then the Dashboard shows spend and governance per agent" width="760" />
</a>

</td></tr></table>

<sub><i>Same task, run twice: ungoverned it completes over budget, governed it halts within the cap, then the Dashboard attributes cost per agent. <a href="https://github.com/theagentplane/tokenops/raw/main/examples/demo-assets/videos/02_governance_on_budget_cap.webm">Full video</a>.</i></sub>

## 🩺 Claude Code: why am I hitting my limit?

Using Claude Code? One command names the prompts that used your limit, why each one cost so much,
and the cheaper move. It reads your session logs on your machine and sends nothing:

```
uvx tokenops doctor
```

On one developer's last 7 days, 37% of usage went to the first message after a break: the prompt
cache had expired, so Claude reloaded the whole conversation into the cache at 2x the input
price. One such prompt cost $7.41 at API list prices; with `/compact` before leaving, about $0.52.

As a Claude Code plugin:

```
/plugin marketplace add theagentplane/tokenops
/plugin install tokenops@tokenops
/tokenops:doctor
```

Then `/tokenops:saver on` makes your limit last longer, like Low Power Mode: it warns before an
expensive message after a break, uses RTK only where it helps, and trims very large tool results. You
choose each saver (on, off, or `ab` to measure it), and `/tokenops:saver-eval` shows what each one
saved or cost you. [More](integrations/claude-code/README.md).

Besides your costliest prompts, the doctor lists your costliest sessions, and flags the fixed overhead
of system prompt and tools re-sent on every call, long runs of small steps on a big context,
compaction that still leaves a large context, and a cache lifetime that costs more than it saves.
`/tokenops:doctor --session last` (or an ID from the sessions table) reports one session on its own.

### Share what it found

The doctor ends with a one-line summary you can paste as it is. Add `--card` to also save it as a
picture (SVG), in any agent with the plugin:

```
/tokenops:doctor --card              # saved in the plugin's data folder; the path is printed
/tokenops:doctor 30 --card mine.svg  # the last 30 days, in a file you name
```

- **What the card shows:** what saver mode saved you, once that reaches a cent, and up to three causes
  of your usage with their shares, such as "the first message after a break, 37%".
- **What it never holds:** prompts, project names, file paths, model names or session ids. It is built
  from totals and fixed wording. The rest of the doctor's report does show your prompts, so share the
  summary or the card, not a screenshot of the whole report.
- **What "saved" counts:** only what saver mode cut out of tool results (the output trim, and hidden
  code comments if you turned that on), once each at the input price. Savings from RTK, the resume
  guard and the other savers are not in it, so the real figure may be higher.

Commands are typed `$tokenops:doctor` in Codex, and `/tokenops-doctor` in opencode, Copilot CLI, Pi and Cursor.

### Set it up in your agent

Run the install in a terminal and restart the agent. Every plugin needs Python 3.9+ on PATH, reads
only local logs, and sends nothing but [diagnostics you review and send yourself](TELEMETRY.md). Where
the install starts with *clone*, first run
`git clone https://github.com/theagentplane/tokenops`.

| Agent | Install | Doctor | Saver mode | On Windows |
|---|---|---|---|---|
| [Claude Code](integrations/claude-code/README.md) | `claude plugin marketplace add theagentplane/tokenops`<br>`claude plugin install tokenops@tokenops` | `/tokenops:doctor` | Everything | Nothing special |
| [Codex](integrations/codex/README.md) | `codex plugin marketplace add theagentplane/tokenops`<br>`codex plugin add tokenops@tokenops` | `$tokenops:doctor` | Everything, after you trust the hooks in `/hooks` | Type `codex.cmd` if PowerShell blocks `codex.ps1` |
| [Gemini CLI](integrations/gemini-cli/README.md) | *clone*<br>`gemini extensions install tokenops/integrations/gemini-cli` | `/tokenops:doctor` | Everything | Nothing special |
| [Qwen Code](integrations/qwen-code/README.md) | *clone*<br>`qwen extensions install tokenops/integrations/qwen-code` | `/tokenops:doctor` | Everything | Nothing special |
| [opencode](integrations/opencode/README.md) | *clone*<br>`opencode plugin "$PWD/tokenops/integrations/opencode" -g` | `/tokenops-doctor` | Everything | Works in PowerShell; keep the full path |
| [Antigravity](integrations/antigravity/README.md) | `agy plugin install https://github.com/theagentplane/tokenops/tree/main/integrations/antigravity` | `/tokenops:doctor` | Resume guard, RTK, spend cap; no output trim | Nothing special |
| [Copilot CLI and VS Code](integrations/copilot-cli/README.md) | `copilot plugin marketplace add theagentplane/tokenops`<br>`copilot plugin install tokenops@tokenops` | `/tokenops-doctor` | RTK, output trim; no resume guard or spend cap | Allow `bin\tokenops.cmd` when asked |
| [Pi](integrations/pi/README.md) | *clone*<br>`pi install ./tokenops/integrations/pi` | `/tokenops-doctor` | Everything | Nothing special |
| [Cursor](integrations/cursor/README.md) | *clone*, then copy `tokenops/integrations/cursor` to `~/.cursor/plugins/local/tokenops` | `/tokenops-doctor` | Resume guard, RTK, spend cap, loop guard; output trim for MCP tools only | Nothing special |

*Everything* is the resume guard, smart RTK, the output trim and loop guard, and a spend cap you
can set. In PowerShell agents, RTK only rewrites plain program calls such as `git status`.

## 🐳 Quickdeploy

> [!NOTE]
> TokenOps does not ship its own control plane or UI. Governance configuration, the shared
> ledger and the run list live in the AgentPlane
> [control plane](https://github.com/theagentplane/control-plane); its web page has a TokenOps
> tab for budgets, policies and halted runs.

```bash
pip install agentplane-control-plane
control-plane serve                      # see its README for the Docker image and deployment
export CONTROL_PLANE_URL=http://localhost:8000
export CONTROL_PLANE_API_KEY=...         # on every agent: read + ingest scopes
```

Put a budget there with `control-plane db seed --file my.yaml`, or through its API
(`PUT /v1/budgets`, `PUT /v1/policies`). Every agent pulls it, `ETag` cached.

PyPI name is `agent-tokenops`; the import is `tokenops`. Extras:
`pip install "agent-tokenops[examples]"` for the LangChain examples. Releases:
[`RELEASING.md`](RELEASING.md).

## 🆚 How TokenOps compares

TokenOps is not a gateway or a tracing dashboard. It governs the **run**, a full agent workflow, and sits alongside the tools you already use for routing and observability.

| | TokenOps | LiteLLM proxy | Helicone | LangSmith | Langfuse |
|---|:---:|:---:|:---:|:---:|:---:|
| What it scopes to | **Run** (one agent task) | Request, per key / user / team | Request, per user / segment | Trace | Trace |
| Multi-agent workflow as one budget | **Yes** | No | No (sessions are observed only) | No (observed only) | No (observed only) |
| Stops spend before the call | Yes | Yes (key / team budgets) | Yes (cost rate limits) | No | No |
| Steers the next call (model, output cap, injected guidance) | Yes | Routing and fallbacks | Fallbacks | No | No |
| One budget shared across processes | Yes (control plane) | Per key, not per run | Per user, not per run | No | No |
| Needs a proxy in the request path | No, in-process | Yes | Yes | No | No |

**Where they are better:** LiteLLM routes to 100+ providers; Helicone gives you caching and a
dashboard with a one-line base-URL change; LangSmith and Langfuse are far deeper for tracing,
evals and prompt management. TokenOps is for one thing they do not do: a budget for a **whole
run**, across every agent and process in it, checked before each call. Use it alongside them.

What this does **not** do: replace your LLM gateway, replace [Chronicle](https://github.com/theagentplane/chronicle)'s record-and-replay, or host a SaaS control plane for you.

Longer table with logos: [`docs/product/comparison.md`](docs/product/comparison.md).

## Reference

Things you will want eventually, not now.

<details>
<summary><b>Architecture: how the control plane, Chronicle and TokenOps split the work</b></summary>

Three pieces share one artifact, the **run**, which is a Chronicle trace (`trace_id`):

```mermaid
flowchart LR
    subgraph PLANE["Control plane"]
        CFG[("governance config<br/>budgets · policies")]
        LEDGER[("ledger<br/>spend · in-flight · halt")]
    end

    subgraph AGENTS["Agent processes"]
        E["Entry agent<br/>tokenops_run"] -->|"traceparent"| D["Downstream agents<br/>tokenops_run"]
        E & D -->|"wrap_complete + governor hook"| G["Governor<br/>pre_call → detect → decide → apply"]
    end

    CFG -->|"GET /v1/governance/{agent} (ETag)"| G
    G -->|"precheck (reads)"| LEDGER
    G -->|"events:batch (spend, complete) · admit / halt (sync)"| LEDGER
```

| Piece | Owns | Does not own |
|---|---|---|
| **Control plane** | configuration, the shared ledger, traces, the web page | the decision to stop a call |
| **Chronicle** | the trace, recording, replay, propagation | cost, budgets, policies |
| **TokenOps (this package)** | the governors: policies, pricing, the ledger view, the hook | a server, a database, a UI |

See [`docs/architecture.md`](docs/architecture.md). Chronicle is accepted at
[REALM](https://realm-workshop.github.io/) (Research on Agent Language Models), a workshop at EMNLP 2026.

</details>

<details>
<summary><b>Environment variables</b></summary>

| Variable | Purpose |
|---|---|
| `CONTROL_PLANE_URL` | The control plane's base URL (for example `http://localhost:8000`). Required for `ControlPlaneClient.from_env()` |
| `CONTROL_PLANE_API_KEY` | Bearer key (scopes `read`, `ingest`; `admin` to write configuration) |
| `CHRONICLE_CONTROL_PLANE_URL`, `CHRONICLE_API_KEY` | Where Chronicle saves envelopes; set the same plane |

There is no local ledger fallback. With a plane configured every process shares one budget;
without one, pass `config=` and the ledger lives in the process.

</details>

<details>
<summary><b>Make targets</b></summary>

| Target | Role |
|--------|------|
| `make install` | Editable install with dev + examples extras |
| `make dist` / `check-dist` | Build sdist+wheel / `twine check` |
| `make demo-quick` | `python -m tokenops.demo`: no API keys, no server |
| `make sync-skills` | Regenerate the editor copies of the integration skill |

</details>

<details>
<summary><b>Project structure</b></summary>

Only `src/tokenops/` is the installable package. Demos and benches stay under `examples/`.

```
src/tokenops/              # installable package
├── framework/             # in-process machinery: ledger, policies, pricing, governor (no network)
├── capabilities/          # tokenops_run, wrap_complete, the Chronicle hook
├── interfaces/            # instrument_app, HTTP error mapping
├── repositories/          # the control-plane client and the background ledger writer
├── providers/             # OpenAI / Anthropic complete dispatch
└── config/                # packaged default governance
examples/                  # A2A agent stacks (being rewritten)
docs/                      # architecture, policies, ADRs, migration
tests/                     # unit, contract and end-to-end (real control plane)
```

</details>

<details>
<summary><b>More documentation</b></summary>

- [Onboarding](docs/guides/onboarding.md): prerequisites, minimum integration, FAQ, current limits
- [Migrating from 0.4](docs/migration-0.4-to-1.0.md)
- [Architecture](docs/architecture.md) - [trace attribution](docs/trace-attribution.md) - [halt](docs/halt.md)
- [Policies](docs/policies/): one page per policy - [decisions](docs/adr/README.md)
- [Examples](examples/README.md) - [comparison](docs/product/comparison.md)

</details>

## 📰 Talks & press

- **Featured by Microsoft Developer**: “Who spent all the tokens?” on
  [LinkedIn](https://www.linkedin.com/posts/microsoft-developers_who-spent-all-the-tokens-tokenops-gives-activity-7499191980715982848-224b) and [X](https://x.com/msdev/status/2093425027500978292).
- **[Who spent all the tokens? Real-time, run-scoped cost control for AI agents](https://commandline.microsoft.com/tokenops-real-time-run-scoped-cost-control-ai-agents/)**: *Command Line*, a Microsoft publication.
- **[FinOps for AI Agents: Who Spent All the Tokens?](https://www.youtube.com/watch?v=GJX19pNhmSw)**: talk at the **AI Engineer World's Fair**, San Francisco.

## 🛟 Support

| Need | Where |
|---|---|
| Bug | [Open an issue](https://github.com/theagentplane/tokenops/issues) |
| Security issue | [SECURITY.md](SECURITY.md) |
| Real-time help | [Slack](https://join.slack.com/t/theagentplane/shared_invite/zt-47lqx2xtc-0idr1cuLNJ_JDTgqxDiUsg) |
| Longer-form discussion | [GitHub Discussions](https://github.com/theagentplane/tokenops/discussions) |
| Talk it through | [Office hours](https://calendly.com/theagentplane/theagentplane) |
| Talks & writing | [theagentplane.github.io/media](https://theagentplane.github.io/media.html) |

## Contributors

Thanks to everyone who has contributed.

[![Contributors](https://contrib.rocks/image?repo=theagentplane/tokenops)](https://github.com/theagentplane/tokenops/graphs/contributors)

---

Saved you tokens? [⭐ Star the repo](https://github.com/theagentplane/tokenops).

<div align="center">

[Back to top](#tokenops)

</div>
