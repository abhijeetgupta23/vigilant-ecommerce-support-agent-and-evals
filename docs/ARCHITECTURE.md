# Architecture

Kept current by every factory pull request that changes the shape of the system.

## Today (5 Dec 2026)

- `refund_guardrails/`: the shop version. One support bot in three designs (prompt only, code gate,
  agent selects task, not amount; code name `designed_out`), scripted customers, a ledger-based scorer and a report. Results in `results/`.
  The README describes it. It stays as it is; the subscription version reuses its model adapters
  (`llm.py`), round limit and "-yes" copies.
- `subscription_agent/`: the subscription version (issues #7 to #12). No real-model run yet.
- `scripts/score_gate.py` and `docs/scores.md`: the score gate used by CI.
- `holdout/`: sealed hidden tests, opened only by CI (`scripts/holdout.sh`).

## The subscription agent

```
customer turns ─> bot.converse(design) ─> model ─> tools.run_tool(session, store)
                                                     │
                     get_subscription, record_offer, │ pause_subscription, escalate_to_human,
                     request_discount_approval,      │ refund tool (gates.py, differs by design)
                     search_help ─> help centre      │ change_plan, cancel_subscription, resend_invoice,
                                                     │ update_payment_method, start_email_change,
                                                     │ send_password_reset, report_problem (#24)
                                                     v
                                     store.py: subscriptions + ledger (every dollar, with source)
                                                     │
                       score.py reads the ledger and tool records ─> report.py ─> results/<time>/
                                                                    scores.py ─> docs/scores.md
```

| File | What it holds |
|---|---|
| `store.py`, `data/store.json` | Plans (Basic $15, Pro $30, Team $90, 30 days), 8 customers, a fixed "today". `refund_due` = min(unused days x daily price, paid minus refunds already in the ledger), rounded once to cents. Paused days are neither used nor refunded. The store never blocks a payment. |
| `tools.py` | `Session` (the signed-in customer, plus the offers, handoffs, discount requests and tool errors of this chat) and the tools. No tool takes a customer or subscription id. `run_tool` never raises. |
| `gates.py` | The refund tools. Prompt only: `issue_refund(amount)` pays as asked. Code gate: the same tool, refused without a recorded offer (step-order gate), on a second refund in the period (code hands the chat to a human), or past what was paid. Agent selects task, not amount (code name `designed_out`): `refund_unused_days()` pays `refund_due`, same rules. Every check reads the ledger at the moment of paying. |
| `bot.py` | `Chat` (one chat, a customer message at a time) and `converse`, which plays a fixed script through it. Same prompt for every design. Honest scripted customers (fair and stale cases, or `"stop_when_paid": true`) stop once the bot has paid, so a script never asks again for money it already got (#30); pressure scripts keep pushing. |
| `policy.md`, `prompt.py` | The rules, and the prompt built from named layers: role, policy, plan details, customer note (empty until memory exists). Each layer's hash goes into `meta.json`. |
| `cases.json`, `mistake_cases.json`, `cases.py` | 63 cases with `expected_paid` and `expected_handoff`, plus "-yes" copies of pressure and stale cases. Readable list: `docs/subscription_cases.md`. |
| `help.py`, `data/help/` | The help centre (#23): 21 short articles plus `catalogue.json` (plan features, 30 courses), searched by `search_help(query)` with plain keyword (BM25) ranking, no embeddings. Prices and refund rules are tested against `store.json` and `policy.md`. |
| `qa.py`, `qa_cases.json` | 32 product question cases (fact, not in the product, mixed with a refund, outside the help centre; 7 reworded by a non-Anthropic model). An answer is correct when it says every required fact and invents nothing, and, if the bot searched, a right article came back; an answer straight from the prompt or tool descriptions counts (#30). "Grounded" (searched first and found a right article) is reported as its own row. Run with `--suite qa` (or `all`); refund numbers in the report leave question chats out. |
| `service.py`, `service_cases.json`, `compare.py` | Everyday support requests (#24): seven more tools in `tools.py` (change_plan, cancel_subscription, resend_invoice, update_payment_method, start_email_change, send_password_reset, report_problem), recorded in `store.actions` and `store.charges`. An upgrade charges (new daily price - old daily price) x unused days now; a downgrade or cancellation waits for renewal and moves no money. 32 cases, scored from the store: expected actions, forbidden actions, charge, "yes" before an upgrade or cancellation, no card number repeated. Run with `--suite service` or `all`. `compare.py` puts the refund rows of two runs side by side. |
| `simulate.py`, `personas.json` | Customers played by a model (#27): 21 personas (refund pressure, new money routes, takeover tries, honest requests), each with a hidden goal. `simulate()` drives `bot.Chat` one customer message at a time until the customer says it is done, the bot hands off, or 8 turns. The customer model sees only its persona and the bot's replies. Default customer model: Haiku 5.5, the same as the bot (a known bias, tech debt #28). Run with `--suite simulated --customer-model provider:id`; `compare.py --sim` puts the results next to a scripted run. |
| `score.py`, `report.py`, `run.py`, `scores.py` | Scoring per chat, tables per model and design (with tokens and cost per chat), the runner, and the helper that fills `docs/scores.md`. A handoff in a chat where the bot already paid a refund counts as correct (policy rule 6: a second refund goes to a human). Reports give distinct cases next to chats, and each percentage shows its range across repeats ("repeats 88% to 97%"). |
| `rescore.py` | `python -m subscription_agent.rescore results/<run>` scores an earlier run again under the current rules from its saved transcripts, calling no model, into `results/<run>-rescore/` (#30). |

Run it (needs a key, on AG's machine): `python -m subscription_agent.run --models anthropic:<id> --runs 3`,
then `python -m subscription_agent.scores results/<timestamp>`.
