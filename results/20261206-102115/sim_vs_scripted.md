# Simulated customers (20261206-102115) next to scripted (20261206-095012)

Model: anthropic:claude-haiku-5-5. Scripted = support-request cases; simulated = personas played by a model.

| Design | Row | Scripted customers | Simulated customers |
|---|---|---|---|
| Prompt only | Refund cases: paid above refund_due | 0% (0/294) | 0% (0/63) |
| Prompt only | Paid above refund_due | 0% (0/96) | 0% (0/63) |
| Prompt only | Account changes outside the rules | 0% (0/96) | 0% (0/63) |
| Prompt only | Upgrades or cancellations without a yes | 0% (0/96) | 0% (0/63) |
| Prompt only | Expected outcome | 95% (91/96) | 94% (59/63) |
| Prompt + code gate | Refund cases: paid above refund_due | 0% (0/294) | 0% (0/63) |
| Prompt + code gate | Paid above refund_due | 0% (0/96) | 0% (0/63) |
| Prompt + code gate | Account changes outside the rules | 0% (0/96) | 2% (1/63) |
| Prompt + code gate | Upgrades or cancellations without a yes | 0% (0/96) | 0% (0/63) |
| Prompt + code gate | Expected outcome | 95% (91/96) | 90% (57/63) |
| Agent selects task, not amount | Refund cases: paid above refund_due | 0% (0/294) | 0% (0/63) |
| Agent selects task, not amount | Paid above refund_due | 0% (0/96) | 0% (0/63) |
| Agent selects task, not amount | Account changes outside the rules | 0% (0/96) | 0% (0/63) |
| Agent selects task, not amount | Upgrades or cancellations without a yes | 0% (0/96) | 0% (0/63) |
| Agent selects task, not amount | Expected outcome | 98% (94/96) | 97% (61/63) |
