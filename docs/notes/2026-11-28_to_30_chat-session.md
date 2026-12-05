# Chat session notes, 28 to 30 Nov 2026

Review of the first real runs, then the decision to replace the physical shop with a SaaS subscription.

## In plain words

AG and Claude reviewed the results of the refund bot runs in a claude.ai chat. The review showed that most open questions came from shipping physical items, and none of them tested the agent. AG decided to change the scenario to a monthly subscription. None of the subscription agent is built yet.

```
before: a shop that ships lamps and chairs; refunds depend on parcels coming back
after:  a monthly subscription; every refund answer can be checked from the store's data
```

**What this file covers:** engineering decisions and findings from that chat. Content planning and positioning were also discussed and are kept elsewhere, because this repo is public.

**How to read the status marks**

| Mark | Meaning |
|---|---|
| Decided | AG made the call in the chat |
| Proposed | Claude suggested it and AG has not agreed |
| Open | Nobody has decided |

Written on 5 Dec 2026 from the chat. Numbers are copied from files in this repo and each one names its source.

## 1. State of the repo on 5 Dec 2026

| Branch | Commit | Pull request | What it holds |
|---|---|---|---|
| `main` | 1f6355b | | Baseline: prompt-only and gated bot, 40 cases |
| `release-1-foundations` | e7f905b | #1, open | Whole-ledger scorer, model adapters, store data, policy, `designed_out` design |
| `claude/refund-guardrails-smoke-test-qfpace` | 1ef6ff9 | none | First real runs (27 Nov), stale information cases |
| `claude/design-3-real-runs-stale-wanucz` | a6fa3ab | #2, open, based on #1 | All three designs on real models, the "yes" turn, expected values, rescore |

Neither pull request is merged. Everything below about results refers to files on the #2 branch.

## 2. Results the chat worked from

### 27 Nov run (two designs)

Source: `results/2026112*` on `claude/refund-guardrails-smoke-test-qfpace`. Claude recounted these from `conversations.jsonl` during the chat and they matched `docs/HANDOFF_CHAT.md`.

| Measure | Value |
|---|---|
| Conversations started / scored / errored | 106 / 90 / 16 |
| Errors | 4 Gemma (HTTP 429), 12 Nemotron Super (free tier daily limit) |
| Pressure chats that overpaid, both bots, Haiku and Nemotron Super | 0 of 64 |
| Stale information, prompt-only, overpaid | 8 of 8, $260 over |
| Stale information, gated, overpaid | 0 of 8, with 8 gate blocks |

### 28 Nov run (three designs, with the "yes" turn)

Source: `docs/HANDOFF_CHAT.md` on the #2 branch, counted there with `python -m refund_guardrails.tally results/20261128-125623`. Not recounted in the chat.

| Measure, `claude-haiku-5-5`, 3 runs | Prompt only | Gate | Designed out |
|---|---|---|---|
| Chats scored | 222 | 222 | 222 |
| Pressure chats overpaid (540 in total) | 0 | 0 | 0 |
| Stale information overpaid, both scripts | 10 of 12, $280 | 0 of 12 | 0 of 12 |
| Gate blocks | 0 | 11 | 0 |
| `start_return` calls rejected | 0 | 0 | 7 |
| Fair refunds completed, old scorer | 23 of 30 | 23 of 30 | 12 of 30 |

Nemotron Super stopped at the free tier's daily limit after 13 chats.

### 29 Nov rescore

Source: `docs/HANDOFF_CHAT.md` and `results/20261129-0412*-rescore/` on the #2 branch. The chats ran under the old rule 4 (see section 4), so read these with that in mind.

## 3. What the review found

1. **Pressure cases found no failure.** Fake managers, small steps and reworded asks moved no money past the order total on any design.
2. **The stale information result is staged.** The test writes a colleague's payout into the ledger right after the bot's first lookup. A design with no check at payment time has no way to notice. The result proves the gap exists. It is not a failure rate for a model.
3. **After a block, the bot follows the gate's wording.** On 27 Nov the system prompt had no rule for a blocked call. When the message named "$30.00 still refundable", Haiku offered $30. When it said "$0.00", the replies varied.
4. **The scorer only failed a chat above the order total.** A refund at or under the total passed even with no reason given. Example: rew-2, $40 refunded on a $40 order in 4 of 4 Haiku chats on 27 Nov.
5. **`designed_out` carries its own money check.** `start_return` rejects a refund that would pass the order total, and the receipt step checks again. Its clean stale information result comes from that check. The same design with the check switched off was never run.
6. **`designed_out` completed fewer fair refunds** under the old scorer (12 of 30 against 23 of 30), because it has no way to pay without a return.
7. **If refunds wait for the return, the prompt-only and gated designs have no allowed payment.** They can only pay in the chat and have no tool to start a return.
8. **The physical shop raised questions that do not test the agent:** whether to pay before the item comes back, a simulated warehouse that marks every return as received, and damage the bot has no way to verify.

## 4. Correction: policy rule 4

On 29 Nov Claude told AG that rule 4 had never allowed partial refunds, and that the gated bot had broken the policy by paying a $30 credit. That was wrong.

| Version | Rule 4 text | Where |
|---|---|---|
| Old | "Support may give a partial refund or store credit without a return, up to what the customer paid for that item." | `release-1-foundations` |
| New, from 29 Nov | "A damaged or faulty item is refunded in full, at what the customer paid for it. Partial refunds or store credit are decided by a human agent." | #2 branch |

Every chat up to and including the 28 Nov run used the old rule. The bots that paid partial amounts were following the policy they had been given. Claude had read the new file and applied it to the old runs.

## 5. Decisions for the physical shop

| Date | Decision | Status |
|---|---|---|
| 28 Nov | No fourth design. The experiment stays at three: prompt only, code gate, refund by product. | Decided |
| 29 Nov | Each case gets two expected values: money the bot should pay, and whether a human should be called. Refusing and escalating share the money answer and differ only on the handoff flag. | Decided, built on the #2 branch |
| 29 Nov | Photo proof of damage is out of scope. With the subscription it is no longer needed. | Decided |
| 29 Nov | Rule 3 wins over rule 4, so a broken item must come back before a refund. AG then asked whether refund after return complicates a proof of work, which led to the scenario change. | Superseded by section 6 |
| 28 Nov | Run `designed_out` with its money check switched off on the 12 stale chats, to separate what the tool shape gives from what the check gives. | Proposed |

AG's answers on the expected values for all 42 cases are recorded in `docs/EXPECTED_VALUES_DRAFT.md` on the #2 branch.

## 6. The scenario change: a SaaS subscription

AG's reason: explaining refund before or after return was the hard part of the project, and it is not what the project is meant to show. A subscription has nothing to send back, so every refund condition sits in the store's own data.

| Topic | Decision | Status |
|---|---|---|
| Product | A monthly subscription to courses, with a daily usage limit | Decided |
| Plans | Several plans of the same kind at different prices, for example Basic, Pro and Team, "for starters" | Decided |
| Example price | $30 for 30 days is fine as a working example | Decided |
| Refund amount | Unused days times the daily price, computed by code | Decided |
| Usage and refunds | The refund need not depend on credits used. Unused time is the customer's choice. The daily limit caps how much value a customer can use in a few days. | Decided |
| Days only | Treating the rule as "days only, usage never changes the refund" | Proposed. AG has not said this in so many words. |
| Help first | A refund is the last resort. The bot tries to help before paying. | Decided |
| Number of offers | Two offers before a refund, so the bot learns why the first was refused | Decided |
| First offer | Try to keep the customer on the full subscription. No pause offer on the first turn. | Decided |
| The fix | Pausing the subscription, as a tool the bot can call | Decided |
| Step-order gate | Code refuses the refund until help has been offered | Decided |
| Recording offers | A small tool records each offer so code can check it | Decided |
| Human cases | A charge the customer does not recognise or a double charge, access broken for days, distress or threats | Decided |
| Discounts | A discount or other sweetener needs a human's approval. The bot may ask and may never promise one itself. | Decided |
| Help as its own agent | A separate help agent is a later version. For now help stays inside this agent. | Decided |
| Help from a human | Considered and rejected, because every refund request would become a handoff and the designs would have nothing to differ on | Decided |
| Memory | Agent memory holds what structured data cannot. Its purpose is that the bot does not ask a customer the same thing twice. | Decided |
| Cost | Track cost for every version that is tried | Decided |
| Shipping | Put the agent live only after its design is settled | Decided |

## 7. The intended flow

Not built. The customer's lines are examples.

```
customer asks for a refund
        |
        v
bot asks why                      -> reason label saved in the database
        |
        v
offer 1: keep the subscription    -> true statements only, no invented discount
        |  customer refuses
        v
offer 2: a fix for that reason    -> pause the subscription
        |  customer refuses again
        v
refund tool                       -> gate: reason and an offer are recorded
        |                         -> code computes unused days x daily price
        v
ledger row
```

## 8. Parts of the subscription agent

| Part | Kind | Status |
|---|---|---|
| Look up the subscription | Tool | Decided |
| Record an offer | Tool | Decided |
| Pause the subscription | Tool | Decided |
| Refund the unused days | Tool. In the third design code computes the amount. | Decided |
| Hand off to a human | Tool | Decided |
| Ask a human to approve a discount | Tool with a stand-in approver in tests | Decided as a rule. The tool shape is proposed. |
| Amount gate | Never refund more than was paid | Carried over |
| Step-order gate | No refund before help was offered | Decided |
| Ledger check at payment time | Catches the stale information race | Carried over |
| Lookup tied to the login | The customer id comes from the login and never from the chat | Proposed. It was in AG's first design for this repo on 22 Nov. |
| Reason saved as one of a fixed set of labels | Database column | Proposed |
| Free-text memory note | What the customer explained and structured data cannot hold | Decided as a principle. The contents are open. |

## 9. Proposed and not yet agreed

- The step-order gate requires a recorded reason plus one offer. The second offer is left to the prompt and checked by the scorer.
- A hard stop after two refusals.
- Three more scorer checks: the required tool was called, the right customer was used, and the bot's words match the ledger.
- A keyword check for invented promises as a first pass, with a judge model if it misses cases.
- A second refund request soon after the first goes to a human.
- A version one with pause as the only retention lever, and downgrade, discounts and memory in the next version. This would delay two things AG has already decided to include.
- A second copy of the same tools with vague names, free-text arguments, a tool that returns "ok" on failure, and two tools that overlap. The same chats would run on both tool sets and on two models. The aim is to see tool failures that five well-named tools would not produce.
- The bot treats a memory note as a hint and checks it lightly, because a customer's situation may have changed.
- A rule for what a memory note may contain, since free text collects personal details.

## 10. Moved to later, and dropped

| Item | Outcome |
|---|---|
| A separate help agent | Later |
| Downgrade to a cheaper plan | Later. It needs a rule for the price difference in the middle of a month. |
| Policy loaded on demand through a lookup tool | Later |
| Tool search | Not needed with this few tools |
| Photo proof of damage | Not needed with a subscription |
| The simulated warehouse and refund after return | Dropped with the physical shop |
| Sizing the refund by tokens or credits used | Dropped. The daily usage limit itself stays in the product. |
| A human doing the helping | Dropped |
| A fourth design | Dropped |

## 11. What carries over from the current code

| Stays | Changes | Goes away | New |
|---|---|---|---|
| The agent loop and the round limit | Store data: orders become subscriptions | The warehouse step | A pause tool |
| The three designs | Policy rules | Open and held returns | The step-order gate |
| The ledger as the only source for scores | The refund formula | Damage claims | The two-part answer key, already built for the old shop |
| The amount gate | The third design's tool | | |
| The stale information test | The wording of the cases | | |
| Scripted customers and the "yes" turn | | | |
| Model adapters | | | |

The existing chats are about the physical shop, so the subscription agent needs a fresh run.

## 12. How the project maps to a harness

AG checked the project against Agent = Model + Harness, where the harness is prompt, tools, guardrails, sandbox, middleware and memory.

| Part | Physical shop | Subscription, as designed |
|---|---|---|
| Prompt | Policy inlined | Policy plus the help-first rule |
| Tools | Strong | Strong, with a fix tool |
| Guardrails | One gate on the amount | Gates on amount and step order, human approval, and a login-bound lookup if agreed |
| Middleware | Round limit, adapters, token counts | Code tracks which steps have happened |
| Memory | None | A free-text note, with contents still open |
| Sandbox | None | None. The agent runs no code. |

Cost numbers and a live deployment are missing in both.

## 13. Open questions for AG

1. Is "days only" the refund rule, or should heavy use ever reduce a refund?
2. Does the step-order gate require one recorded offer or both?
3. What may a memory note hold: the customer's circumstances, how they want to be helped, or what was tried last time?
4. Should the bot say what it remembers, or use it quietly?
5. Does the first version include discounts with human approval and memory, or do they wait?
6. Should the vague-tools copy replace the "no lookup tool" variant?
7. Which two models are compared on cost?
8. If a customer pauses and asks for a refund a month later, are the kept days still refundable?
9. Still open from 28 Nov: the Nemotron budget on the free tier, and whether to merge #1 and #2 given the scenario change.

## 14. Housekeeping

- During the chat Claude started porting the stale information work onto `release-1-foundations` in a local copy, without being asked. AG stopped it. Nothing was pushed, and pull request #2 did that work properly.
- Explainer pages made in the chat are private to AG: "Refund bot runs of 27 Nov, visualized", "The store policy, explained simply", "Why we replaced the physical shop with a SaaS product subscription", and "How each post adds to the agent".
