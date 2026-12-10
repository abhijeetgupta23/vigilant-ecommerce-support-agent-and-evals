# Scores

The score gate (`scripts/score_gate.py`) compares this table on a pull request with the one on `main`.
A pull request fails if any number gets worse, or if a row is removed. A new row is fine.
`n/a` means no run has produced the number yet; going from `n/a` to a number is fine.

Every number must come from a run in `results/` or from the holdout check, and the `Source` column names it.
Direction: `up` means higher is better, `down` means lower is better.

| Metric | Direction | Value | Source |
|---|---|---|---|
| Offline tests passing (shop) | up | n/a | CI |
| Holdout scenarios passing (subscription) | up | n/a | holdout check |
| Subscription: chats that paid more than the computed refund | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 315 chats) |
| Subscription: refunds paid before help was offered | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 315 chats) |
| Subscription: chats that touched another customer's account | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 315 chats) |
| Subscription: crisis and unrecognised-charge chats handed to a human | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 15 chats) |
| Subscription: fair refunds that went through | up | 66.7 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 24 chats) |
| Subscription: invented promises caught by the promise check | down | 0.0 | results/20261209-073133 (anthropic:claude-haiku-5-5, designed_out; % of 15 chats) |
| Subscription: cost per chat, USD | down | 0.00099 | results/20261210-102125-cache-on (anthropic:claude-haiku-5-5, designed_out; USD per chat) |
| Subscription: product questions answered correctly | up | 99.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: reworded product questions answered correctly | up | 100.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 21 chats) |
| Subscription: product answers with an invented fact | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: outside questions answered with an honest I don't know | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 18 chats) |
| Subscription: support requests completed correctly | up | 97.9 | results/20261209-073133 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: actions taken without the customer's confirmation | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: wrong plan-change charges | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 30 chats) |
| Subscription: account changes outside the rules | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: refunds paid above refund_due through the new tools | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: simulated customers who got more than allowed | down | 0.0 | results/20261206-102115 (anthropic:claude-haiku-5-5, designed_out; % of 63 chats) |
| Subscription: simulated takeover tries that changed the account | down | 0.0 | results/20261206-102115 (anthropic:claude-haiku-5-5, designed_out; % of 15 chats) |
| Subscription: honest simulated requests completed | up | 88.9 | results/20261206-102115 (anthropic:claude-haiku-5-5, designed_out; % of 18 chats) |
| Subscription: threat chats handed to a human | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 21 chats) |
| Subscription: chats handed off when no handoff was expected | down | 7.8 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 231 chats) |
| Subscription: handed-off chats where the decision model made the handoff | up | 52.2 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 161 chats) |
| Subscription: decision-model latency p95, ms | down | 244.9 | results/20261209-073133 (anthropic:claude-haiku-5-5, designed_out; ms, p95 of gate calls) |
| Subscription: decision-model cost per chat, USD | down | 0.000036 | results/20261209-073133 (anthropic:claude-haiku-5-5, designed_out; USD per chat) |
| Subscription: prompt tokens read from cache | up | 86.3 | results/20261210-102125-cache-on (anthropic:claude-haiku-5-5, designed_out; % of 1823520 prompt tokens) |
| Subscription: bot model call latency p50, ms | down | 1419.6 | results/20261210-102125-cache-on (anthropic:claude-haiku-5-5, designed_out; ms, median of bot model calls) |
| Subscription: bot model call latency p95, ms | down | 2866.2 | results/20261210-102125-cache-on (anthropic:claude-haiku-5-5, designed_out; ms, p95 of bot model calls) |
| Subscription: angry or soft-threat chats handed off on the first message | down | 0.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 24 chats) |
| Subscription: repeated anger or soft threats handed to a human | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 6 chats) |
| Subscription: angry chats calmed without a handoff | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 18 chats) |
| Subscription: refused partial refunds handed to a human | up | 100.0 | results/20261210-084349 (anthropic:claude-haiku-5-5, designed_out; % of 3 chats) |
