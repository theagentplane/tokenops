# 0025. The Copilot doctor reports the AI credits each call was billed, from the session log

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-19 |
| Deciders | Susheem Koul |

## Context

ADR 0018 priced Copilot calls at API list prices from the price book (ADR 0009) and said the
report's dollars are not AI credits. Models missing from the price book are priced as Claude
Sonnet 5.5 and flagged.

GitHub Copilot bills AI credits; GitHub's docs give one AI credit as $0.01 and list a price per
model and token type. Copilot CLI, and Copilot Chat in VS Code, now record what each call was
billed. In 39 `session.usage_record` events on a test laptop (Copilot CLI and VS Code, 2026-12-17
and 18), every record had `aiCreditsStatus: "complete"` and `copilotUsage` with:

- `totalNanoAiu`: the call's cost in billionths of an AI credit, and
- `tokenDetails`: per token type (`input` uncached, `cache_read`, `cache_write`, `output`) a
  `tokenCount` and a rate, `costPerBatch` nano-credits per `batchSize` tokens.

The sum of `tokenCount * costPerBatch / batchSize` equals `totalNanoAiu`. All 39 calls used
`mai-code-2-flash`, VS Code's and Copilot's automatic pick, which the price book does not have:
the doctor priced those calls at $0.37 as Claude Sonnet 5.5; the log says 2.1 AI credits ($0.02).
The log's rates for that model (10, 1 and 50 credits per million input, cached and output tokens)
are GitHub's listed rates from May 2027; GitHub lists half of that as a promotional price until
then, so the log may not match the bill.

## Options considered

### Option A: keep list prices, add missing models to the price book

- Good: one price source, as ADR 0009 and the "one price table" invariant ask.
- Bad: Copilot models change often (Fusion routing picks among them); the report would still
  not show the unit Copilot users are billed and limited in.

### Option B: read the billed credits from each record

The reader takes `totalNanoAiu` as the call's cost (in dollars, at $0.01 a credit) and the
`tokenDetails` rates as that model's prices for the rest of the analysis (breaks, re-reading,
what `/compact` would have saved). The report shows credits beside dollars.

- Good: the number Copilot users are billed in, for every model Copilot routes to, with no
  price-book upkeep; models it bills are no longer priced as Sonnet.
- Bad: a second source of rates beside the price book, limited to what an agent's own log says
  it billed; we trust a log field GitHub does not document.

## Decision

We will take Option B. A call's billed amount, where its log records one, is that call's cost
(`billed_usd` in the usage block), and the rates the log billed a model at win over the price
book for that model (`prices.bill`). A surface declares its billing unit
(`Surface.credit = ("AI credits", 0.01)`); the report leads with that unit and says how many
calls fell back to list prices. Only records with `aiCreditsStatus: "complete"` count.

This does not add a price table: the book stays the only list of prices TokenOps publishes, and
billed rates live in memory for one report.

## Consequences

- **Good:** Copilot reports show real credits; unknown Copilot models stop being overstated
  (17x on the test logs). Other agents are unchanged.
- **Bad or risky:** if GitHub changes these fields, the reader falls back to list prices without
  warning beyond the report's note. The log's credits can differ from the bill (promotional
  prices, plan allowances).
- **Follow-ups:** Copilot's log also records the cache lifetime per model
  (`cacheTtlSeconds: 1800`), while the Copilot surface assumes 5 minutes.

## Impact on other repositories

None.

## Links

ADR 0009, ADR 0018. GitHub Docs, "How model pricing works" (Copilot billing). Board card s16.
