"""Fail a pull request when search got worse than on the base branch.

Usage: python scripts/search_gate.py BASE_BASELINE_JSON [BASE_GOLD_JSON]

BASE_BASELINE_JSON is subscription_agent/search_baseline.json as it stands on the base branch: the
offline search scores (hit@k, recall@k, MRR, for fixed keywords and for the raw question) of the last
released search. This branch's search code is scored on the base branch's gold questions
(BASE_GOLD_JSON, default this branch's file), so editing the gold set or the baseline file in the same
PR cannot hide a drop. Offline search is deterministic, so the tolerance only absorbs rounding.

The fixed floors in search_eval.GATE still apply in pytest; this adds "no worse than before".
Exits 1 on any drop larger than TOLERANCE, 0 otherwise (also 0 when the base has no baseline yet).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from subscription_agent.search_eval import GOLD_FILE, load_gold, offline

TOLERANCE = 0.005
METRICS = ("hit@k", "recall@k", "mrr")


def regressions(base: dict, now: dict, tol: float = TOLERANCE) -> list[str]:
    return [f"{way} {m}: {now[way][m]:.3f} < base {base[way][m]:.3f}"
            for way in base if way in now for m in METRICS if now[way][m] < base[way][m] - tol]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    base_file = Path(argv[0])
    if not base_file.exists() or not base_file.read_text().strip():
        print("search gate: no baseline on the base branch yet, skipped")
        return 0
    base = json.loads(base_file.read_text())["scores"]
    gold_file = Path(argv[1]) if len(argv) > 1 and Path(argv[1]).read_text().strip() else GOLD_FILE
    now = offline(load_gold(gold_file))
    bad = regressions(base, now)
    lines = [f"| {w} | {m} | {base[w][m]:.3f} | {now[w][m]:.3f} |" for w in base for m in METRICS]
    print(("search gate: FAIL\n" + "\n".join(bad) if bad else "search gate: pass")
          + "\n\n| query | metric | base | this PR |\n|---|---|---|---|\n" + "\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
