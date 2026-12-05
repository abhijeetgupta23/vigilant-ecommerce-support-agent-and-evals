# Rules for Claude Code in this repo

This repo is built by a software factory: an issue is the spec, a Claude Code session is the line,
checks replace code review, and AG reads an evidence report instead of the diff. How the line works
for people: `docs/FACTORY.md`.

## Picking up work

- Work only on an open issue with the `ready` label. AG adds that label; never add it yourself.
- Take the oldest `ready` issue that no open pull request already links to.
- One issue, one branch, one pull request. Put `Closes #N` in the pull request body.
- If the issue is unclear or its scenarios contradict each other or `docs/notes/`, do not guess:
  comment on the issue with the question, add the `needs-answer` label, remove `ready`, and stop.

## Building

- Read the issue's acceptance scenarios first. They are the spec. Write tests for each scenario
  before the code (red, then green).
- Keep the interface names the issue gives. Hidden holdout checks call them.
- Never open, decrypt, read, write or guess at the holdout tests (`holdout/`, `scripts/holdout.sh`). You get the pass/fail count from CI only.
- Offline tests use a scripted fake model (see `tests/test_offline.py`). No test may need a key or the network.
- `pytest -q` and `ruff check .` must pass before you push.
- Keep the shop version (`refund_guardrails/`) working and its tests passing.
- Never commit keys. Read them from the environment.
- Never invent numbers. A number goes into `docs/scores.md`, the README or a report only if a run in
  `results/` or a CI check produced it, and its source is named next to it.
- `docs/scores.md`: you may add rows and fill in `n/a` with measured values. Never remove a row,
  change a direction, or make a number worse. CI fails the pull request if you do.
- Ask (comment on the issue, as above) before deleting files or changing the case format in a way
  that breaks existing cases.

## Finishing

- Update `docs/ARCHITECTURE.md` when the shape of the system changes, so AG can follow it without reading code.
- Fill in every section of the pull request template. The evidence report is what AG reads.
  Under "What I was unsure about", list every judgement call you made that the issue did not settle.
- Do not merge. Merging follows the tier rules in `docs/FACTORY.md`.
