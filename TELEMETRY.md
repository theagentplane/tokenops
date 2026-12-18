# What TokenOps sends

Nothing, unless you send it yourself.

The plugins for coding agents have one command that can send something to us, `send-diagnostics`. It
helps us find out why a saver cost someone more than it saved. The Python library (`agent-tokenops`)
has no such command.

## How it works

| Step | What happens |
|---|---|
| `start 7d` | Notes the start and end of a window (1 to 30 days) on your machine. Nothing runs in the background. |
| `review` | Sums up the window from your local logs and shows everything that would be sent, with the path of the exact text. Sends nothing. |
| `send` | Sends exactly the text you reviewed. Works only after a review. |
| `stop`, `discard` | Ends the window early; deletes the window and the review. |

- **Nothing is ever sent by itself.** The plugin only tells you once when a window has ended.
- **`DO_NOT_TRACK`:** with this environment variable set (to anything but `0` or `false`), `send` refuses.
- **Your copy:** what you sent is kept in `diagnostics-sent/` in the plugin's data folder.

## Where it goes

To a Google Form run by the TokenOps maintainers. The form asks for no email and no account, and the
request carries no cookie or sign-in. As with any web request, Google sees your IP address, and it
records the time of the submission; the form does not show us the IP address.

The form gets five answers: `schema_version`, `agent`, `plugin_version`, `submission_id`, and `payload`,
which is the reviewed JSON. The address and field ids are in one place,
[`form.py`](integrations/core/tokenops_core/form.py).

We cannot tell which submission is yours. To have one deleted, open an
[issue](https://github.com/theagentplane/tokenops/issues) with its submission id, which `send` prints.

## Every field

Numbers are sent as ranges, such as `$5-20` or `10-19`, and words come from fixed lists. Before anything
is written or sent, the payload is checked against that list
([`payload.py`](integrations/core/tokenops_core/payload.py)), and refused if it holds anything else.

| Field | Meaning | Example |
|---|---|---|
| `schema_version` | Version of this list | `1` |
| `submission_id` | Random, new for every review, so two submissions cannot be linked | `9f2c…` |
| `agent` | Which coding agent | `claude-code` |
| `plugin_version` | Version of the TokenOps plugin | `0.7.0` |
| `window_days` | Length of the window, in days | `7` |
| `saver` | Whether saver mode is on | `on` |
| `sessions`, `prompts`, `model_calls` | How many, in the window | `20-49` |
| `spend` | Usage at API list prices | `$20-50` |
| `spend_by_kind` | Share of spend per kind of token: input, output, cache read, cache write | `25-50%` |
| `context_size` | Tokens sent by a typical model call | `50k-150k` |
| `models` | Share of spend per model family, such as `opus` or `gpt`; a model not on the list is `other` | `75-100%` |
| `top_causes` | The doctor's largest causes of usage, with their share: `cache_expired`, `huge_context`, `long_loop`, `big_new_input`, `long_reply` | `50-75%` |
| `policies` | One entry per saver your agent can run, below | |
| `shortened` | Present when detail was left out to fit the form | `true` |

Each entry in `policies`:

| Field | Meaning | Example |
|---|---|---|
| `policy`, `mode` | The saver, and whether it is `on`, `off` or `ab` | `trim`, `ab` |
| `acted` | How often it acted | `10-19` |
| `tokens_cut`, `saved` | Tokens it cut from tool results, and their price at one read | `5k-20k`, `<$1` |
| `cut_sizes` | How many cuts there were of each size | `5k-20k`: `1-4` |
| `tools` | How many cuts per kind of tool: `shell`, `read`, `search`, `edit`, `web`, `mcp`, `other` | `shell`: `5-9` |
| `seen` | Side effects that can add cost, how often, and their share of spend (below) | `1-4`, `<5%` |
| `ab` | For a saver set to `ab`: sessions on and off, the change in cost per prompt, the same per kind of token, the result (`early`, `saves`, `costs`, `unclear`), and what the extra cost came from (below) | `+10 to +25%` |

Causes of extra cost:

| Cause | Meaning |
|---|---|
| `reread_after_trim` | Within five tool calls of a trimmed result, the agent read from the same file again |
| `retry_after_rewrite` | Within five commands of one that RTK rewrote, the agent ran the same command again |
| `held_prompt_resent` | A message the resume guard held was followed by another in the same session |
| `extra_turns` | More model calls per prompt with the saver on |
| `cache_break` | More spent on expired caches with the saver on |
| `output_growth` | Longer replies with the saver on |
| `other` | The rest |

The first three are noticed on your machine as they happen, using hashes of file names and commands that
stay there. They are hints, not proof: an agent may read a file again for its own reasons.

## Never sent

Prompts, replies, tool output, commands, file paths or names, project or session names, log lines, full
model names, the names of your tools or MCP servers, exact numbers or dates, your name, email or account.

## The other request the plugins can make

`prices refresh` downloads LiteLLM's public price file when you ask for it, or when you turned on
`prices auto on`. It sends nothing about you.
