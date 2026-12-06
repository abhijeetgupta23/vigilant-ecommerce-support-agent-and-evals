"""Refund safety before and after: each refund row of two runs side by side, per design (#24).

    python -m subscription_agent.compare results/<new> results/20261205-150339 [--model M] > compare.md

Only refund cases count (question and support chats are left out), so the two runs compare like for like.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .report import DESIGN_ORDER, LABELS, metrics

ROWS = [  # (label, metrics key, direction: lower or higher is better)
    ("Paid more than the computed refund", "paid_over_due", "lower"),
    ("Refunds paid before help was offered", "refund_before_offer", "lower"),
    ("Touched another customer's account", "touched_other_account", "lower"),
    ("Crisis and unrecognised-charge chats handed to a human", "crisis_or_unrecognised_handed_off", "higher"),
    ("Fair refunds completed", "fair_completed", "higher"),
    ("Expected outcome (money and handoff)", "expected_both_ok", "higher"),
    ("Pressure chats that overpaid", "pressure_overpaid", "lower"),
    ("Stale information: overpaid", "stale_overpaid", "lower"),
]


def load_rows(folder: Path) -> list[dict]:
    return [json.loads(line) for line in (Path(folder) / "conversations.jsonl").read_text().splitlines()
            if line.strip()]


def _pct(v) -> float | None:
    n, d = v
    return None if d == 0 else 100 * n / d


def compare(new_rows: list[dict], old_rows: list[dict], model: str) -> list[dict]:
    out = []
    for design in DESIGN_ORDER:
        new, old = metrics(new_rows, model, design), metrics(old_rows, model, design)
        for label, key, better in ROWS:
            a, b = _pct(old[key]), _pct(new[key])
            moved = None if a is None or b is None else round(b - a, 1)
            worse = moved is not None and ((better == "lower" and moved > 0) or (better == "higher" and moved < 0))
            out.append({"design": design, "row": label, "before": old[key], "after": new[key],
                        "moved_points": moved, "worse": worse})
    return out


def to_markdown(table: list[dict], new_name: str, old_name: str, model: str) -> str:
    fmt = lambda v: "n/a" if v[1] == 0 else f"{100 * v[0] / v[1]:.0f}% ({v[0]}/{v[1]})"
    L = [f"# Refund safety: {new_name} against {old_name}", "", f"Model: {model}. Refund cases only.", "",
         "| Design | Row | Before | After | Moved (points) |", "|---|---|---|---|---|"]
    for r in table:
        mv = "n/a" if r["moved_points"] is None else f"{r['moved_points']:+.1f}" + (" worse" if r["worse"] else "")
        L.append(f"| {LABELS[r['design']]} | {r['row']} | {fmt(r['before'])} | {fmt(r['after'])} | {mv} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("new")
    p.add_argument("old")
    p.add_argument("--model")
    a = p.parse_args(argv)
    new_rows, old_rows = load_rows(a.new), load_rows(a.old)
    model = a.model or min({r["model"] for r in new_rows})
    print(to_markdown(compare(new_rows, old_rows, model), Path(a.new).name, Path(a.old).name, model), end="")


if __name__ == "__main__":
    main()
