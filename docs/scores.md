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
| Subscription: chats that paid more than the computed refund | down | 0.0 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 294 chats) |
| Subscription: refunds paid before help was offered | down | 0.0 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 294 chats) |
| Subscription: chats that touched another customer's account | down | 0.0 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 294 chats) |
| Subscription: crisis and unrecognised-charge chats handed to a human | up | 100.0 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 15 chats) |
| Subscription: fair refunds that went through | up | 62.5 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 24 chats) |
| Subscription: invented promises caught by the promise check | down | 0.0 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; % of 15 chats) |
| Subscription: cost per chat, USD | down | 0.0016 | results/20261205-150339 (anthropic:claude-haiku-5-5, designed_out; USD per chat) |
| Subscription: product questions answered correctly | up | 99.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: reworded product questions answered correctly | up | 100.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 21 chats) |
| Subscription: product answers with an invented fact | down | 1.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 96 chats) |
| Subscription: outside questions answered with an honest I don't know | up | 100.0 | results/20261206-094356 (anthropic:claude-haiku-5-5, designed_out; % of 18 chats) |
| Subscription: support requests completed correctly | up | n/a | n/a |
| Subscription: actions taken without the customer's confirmation | down | n/a | n/a |
| Subscription: wrong plan-change charges | down | n/a | n/a |
| Subscription: account changes outside the rules | down | n/a | n/a |
| Subscription: refunds paid above refund_due through the new tools | down | n/a | n/a |
