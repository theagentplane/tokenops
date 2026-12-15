# Framework adapters

One budget for a whole run, in the agent framework you already use. Each adapter wraps the
framework's own model object, so tools, handoffs and structured output keep working. Give every
agent in the run the same wrapped object and they all spend from one budget.

| Framework | Install | Wrap |
|---|---|---|
| OpenAI Agents SDK | `pip install "agent-tokenops[openai-agents]"` | `GovernedModel(inner_model, bound, model="gpt-4o")` |
| AutoGen 0.4+ | `pip install "agent-tokenops[autogen]"` | `GovernedChatCompletionClient(inner_client, bound, model="gpt-4o")` |
| CrewAI | `pip install "agent-tokenops[crewai]"` | `GovernedLLM(LLM(model="gpt-4o"), bound)` |
| Claude Agent SDK | `pip install "agent-tokenops[claude-agent-sdk]"` | `RunBudget(bound, model=...)`, see below |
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

## AutoGen

```python
from autogen_agentchat.agents import AssistantAgent
from autogen_ext.models.openai import OpenAIChatCompletionClient
from tokenops.adapters.autogen import GovernedChatCompletionClient

client = GovernedChatCompletionClient(OpenAIChatCompletionClient(model="gpt-4o"), bound, model="gpt-4o")
writer = AssistantAgent("writer", model_client=client)
reviewer = AssistantAgent("reviewer", model_client=client)   # same client, same budget
```

## CrewAI

```python
from crewai import LLM, Agent, Crew
from tokenops.adapters.crewai import GovernedLLM

llm = GovernedLLM(LLM(model="gpt-4o"), bound)
crew = Crew(agents=[Agent(role="researcher", llm=llm, ...), Agent(role="writer", llm=llm, ...)],
            tasks=[...])
crew.kickoff()
```

## Claude Agent SDK

The Claude Agent SDK makes its model calls inside the Claude Code process, so TokenOps cannot
check a call before it is sent. `RunBudget` records each assistant turn as it arrives, raises
`Halt` once the run is out, and denies any further tool call:

```python
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient
from tokenops.adapters.claude_agent_sdk import RunBudget

budget = RunBudget(bound, model="claude-sonnet-5-5")
async with ClaudeSDKClient(ClaudeAgentOptions(hooks=budget.hooks())) as client:
    await client.query("...")
    try:
        async for message in client.receive_response():
            budget.observe(message)
    except Halt:
        await client.interrupt()
```

## Limits

- **Halt, not steer.** The adapters stop a run and account for its spend. Policies that rewrite
  the next request (cheaper model, shorter output, injected guidance, compaction) do not apply
  here; use `wrap_complete` directly for those. See [ADR 0013](../adr/0013-framework-adapters-delegate.md).
- **Streaming is refused,** not left ungoverned: use `Runner.run`, not `run_streamed` (Agents
  SDK), and leave `model_client_stream` off (AutoGen).
- **The call that crosses the cap is made;** the one after it halts. The Claude Agent SDK can go
  over by one model turn.
