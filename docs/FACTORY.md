# The software factory

How new work gets built here without AG reading diffs.

```
chat with Claude  ->  issue with acceptance scenarios  ->  AG adds `ready`
        ->  Claude Code session builds it on a branch  ->  CI: tests, lint, holdout, score gate
        ->  pull request with an evidence report  ->  merge by tier
```

## Who does what

| Step | Who | What |
|---|---|---|
| Shape the idea | AG and Claude, in chat | Agree what the change should do |
| Write the issue | Claude | Spec plus acceptance scenarios in plain language, a tier, and the interface names |
| Approve the start | AG | Adds the `ready` label. This is AG's first gate |
| Write holdout checks | A separate Claude session | Turns the scenarios into tests the builder never sees |
| Build | Claude Code, picking up `ready` issues | Follows `CLAUDE.md` |
| Check | GitHub Actions | `pytest`, `ruff`, holdout checks, score gate |
| Report | The builder | Evidence report in the pull request body |
| Merge | By tier, see below | AG's second gate |

## Tiers

| Tier | Meaning | Merge |
|---|---|---|
| `tier:S` | Small, no change to agent behaviour or scores | Auto-merge when every check is green (off until AG turns it on) |
| `tier:M` | Changes behaviour inside one part | AG reads the evidence report, then merges |
| `tier:L` | New part, new design or new numbers | AG reads the evidence report, then merges |

## Why not just coverage

A builder can reach high coverage with tests written to pass its own code. The checks that let AG
skip the diff are:

1. **Scenarios written before the code**, in the issue, agreed in chat.
2. **Holdout checks the builder cannot see.** They are sealed in `holdout/tests.tar.gz.enc`; CI opens them with the `HOLDOUT_KEY` secret and reports only the count passed.
3. **The score gate.** No number in `docs/scores.md` may get worse (`scripts/score_gate.py`).
4. **The evidence report.** Scenarios passed, score changes, behaviour change, and what the builder was unsure about.

## Labels

`ready` (AG only), `needs-answer` (builder is blocked on a question), `factory`, `tier:S`, `tier:M`, `tier:L`.
