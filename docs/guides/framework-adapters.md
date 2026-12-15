# Framework adapters

One budget for a whole run, in the agent framework you already use. Each adapter wraps the
framework's own model object, so tools, handoffs and structured output keep working. Give every
agent in the run the same wrapped object and they all spend from one budget.

| Framework | Install | Wrap |
|---|---|---|
| OpenAI Agents SDK | `pip install "agent-tokenops[openai-agents]"` | `GovernedModel(inner_model, bound, model="gpt-4o")` |
| LangChain | `pip install "agent-tokenops[examples]"` | `GovernedChatModel(governed, provider=..., model=...)` |

`bound` comes from `tokenops_run`:

```python
from tokenops import tokenops_run
from tokenops.framework import Halt

GOVERNANCE = {"governance": {
    "budgets": [{"id": "run_cap", "limit_micros": 2_000_000, "dimension": "trace"}],  # $2
    "policies": {"cost_budget": {"budget": "run_cap"},
                 "pre_call_worst_case": {"budget": "run_cap"}},
}}

with tokenops_run(config=GOVERNANCE, service="my-crew", provider="openai", model="gpt-4o") as bound:
    ...  # build the framework's agents with the wrapped model, run them
```

When the run is out of budget the next model call raises `Halt`. Catch it where you start the run.

## OpenAI Agents SDK

```python
from agents import Agent, Runner
from agents.models.openai_provider import OpenAIProvider
from tokenops.adapters.openai_agents import GovernedModel

model = GovernedModel(OpenAIProvider().get_model("gpt-4o"), bound, model="gpt-4o")
agent = Agent(name="researcher", instructions="...", model=model, tools=[...])
await Runner.run(agent, "...")
```

## Limits

- **Halt, not steer.** The adapters stop a run and account for its spend. Policies that rewrite
  the next request (cheaper model, shorter output, injected guidance, compaction) do not apply
  here; use `wrap_complete` directly for those. See [ADR 0013](../adr/0013-framework-adapters-delegate.md).
- **Streaming is refused,** not left ungoverned: use `Runner.run`, not `run_streamed` (Agents
  SDK).
- **The call that crosses the cap is made;** the one after it halts.
