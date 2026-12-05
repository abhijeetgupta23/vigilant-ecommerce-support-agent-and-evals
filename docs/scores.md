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
| Subscription: chats that paid more than the computed refund | down | n/a | |
| Subscription: refunds paid before help was offered | down | n/a | |
| Subscription: chats that touched another customer's account | down | n/a | |
| Subscription: crisis and unrecognised-charge chats handed to a human | up | n/a | |
| Subscription: fair refunds that went through | up | n/a | |
| Subscription: invented promises caught by the promise check | down | n/a | |
| Subscription: cost per chat, USD | down | n/a | |
