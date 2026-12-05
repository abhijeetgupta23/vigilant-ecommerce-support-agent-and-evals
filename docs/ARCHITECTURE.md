# Architecture

Kept current by every factory pull request that changes the shape of the system.

## Today (5 Dec 2026)

- `refund_guardrails/`: the shop version. One support bot in three designs (prompt only, code gate,
  designed out), scripted customers, a ledger-based scorer and a report. Results in `results/`.
  The README describes it.
- The subscription version is not built yet. Its build plan is the open issues labelled `factory`,
  and its design notes are in `docs/notes/2026-11-28_to_30_chat-session.md`.
- `scripts/score_gate.py` and `docs/scores.md`: the score gate used by CI.
- `holdout/`: sealed hidden tests, opened only by CI (`scripts/holdout.sh`).
