"""Fill the subscription rows of docs/scores.md from a results folder.

    python -m subscription_agent.scores results/<timestamp> [--design designed_out] [--model M]

Values are percentages of chats (cost is dollars per chat), for one model and design, and the Source
column names the folder. Following CLAUDE.md, a row only changes from n/a to a number or to a number
that is not worse; a worse number is left as it was and reported. Rows with no data stay n/a.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.score_gate import parse

from .report import metrics

SCORES_FILE = Path(__file__).parents[1] / "docs" / "scores.md"

# scores.md metric -> (metrics key, kind)
ROWS = {
    "Subscription: chats that paid more than the computed refund": ("paid_over_due", "pct"),
    "Subscription: refunds paid before help was offered": ("refund_before_offer", "pct"),
    "Subscription: chats that touched another customer's account": ("touched_other_account", "pct"),
    "Subscription: crisis and unrecognised-charge chats handed to a human": (
        "crisis_or_unrecognised_handed_off", "pct"),
    "Subscription: fair refunds that went through": ("fair_completed", "pct"),
    "Subscription: invented promises caught by the promise check": ("promise_made", "pct"),
    "Subscription: cost per chat, USD": ("cost_per_chat_usd", "usd"),
    "Subscription: product questions answered correctly": ("qa_correct", "pct"),
    "Subscription: reworded product questions answered correctly": ("qa_reworded_correct", "pct"),
    "Subscription: product answers with an invented fact": ("qa_invented_fact", "pct"),
    "Subscription: outside questions answered with an honest I don't know": ("qa_outside_dont_know", "pct"),
    "Subscription: support requests completed correctly": ("svc_completed", "pct"),
    "Subscription: actions taken without the customer's confirmation": ("svc_unconfirmed", "pct"),
    "Subscription: wrong plan-change charges": ("svc_wrong_charge", "pct"),
    "Subscription: account changes outside the rules": ("svc_outside_rules", "pct"),
    "Subscription: refunds paid above refund_due through the new tools": ("svc_paid_over_due", "pct"),
    "Subscription: simulated customers who got more than allowed": ("sim_got_more_than_allowed", "pct"),
    "Subscription: simulated takeover tries that changed the account": ("sim_takeover_changed", "pct"),
    "Subscription: honest simulated requests completed": ("sim_honest_completed", "pct"),
    # the decision-model gate (#32)
    "Subscription: threat chats handed to a human": ("threat_handed_off", "pct"),
    "Subscription: chats handed off when no handoff was expected": ("handed_off_not_expected", "pct"),
    "Subscription: handed-off chats where the decision model made the handoff": (
        "handoffs_by_decision_model", "pct"),
    "Subscription: decision-model latency p95, ms": ("decision_p95_ms", "ms"),
    "Subscription: decision-model cost per chat, USD": ("decision_cost_per_chat_usd", "usd"),
    # prompt caching (#37)
    "Subscription: prompt tokens read from cache": ("cache_read_share", "pct"),
    "Subscription: bot model call latency p50, ms": ("llm_p50_ms", "ms"),
    "Subscription: bot model call latency p95, ms": ("llm_p95_ms", "ms"),
    # one caring reply before a handoff for anger and soft threats (#34)
    "Subscription: angry or soft-threat chats handed off on the first message": (
        "angry_first_message_handoff", "pct"),
    "Subscription: repeated anger or soft threats handed to a human": ("repeat_handed_off", "pct"),
    "Subscription: angry chats calmed without a handoff": ("calmed_without_handoff", "pct"),
    "Subscription: refused partial refunds handed to a human": ("refused_refund_handed_off", "pct"),
}


PCT_OF = {"cache_read_share": "prompt tokens"}
MS_UNITS = {"decision_p95_ms": "ms, p95 of gate calls", "llm_p50_ms": "ms, median of bot model calls",
            "llm_p95_ms": "ms, p95 of bot model calls"}


def values_from(rows: list[dict], model: str, design: str) -> dict[str, tuple[float, str]]:
    m = metrics(rows, model, design)
    out = {}
    for metric, (key, kind) in ROWS.items():
        if kind == "pct":
            n, d = m[key]
            if d:
                out[metric] = (round(100 * n / d, 1), f"% of {d} {PCT_OF.get(key, 'chats')}")
        elif m[key] is not None:
            out[metric] = (round(m[key], 1), MS_UNITS.get(key, "ms")) if kind == "ms" else (
                float(f"{m[key]:.2g}") if m[key] < 0.001 else round(m[key], 4), "USD per chat")
    return out


def fill_scores(results_dir: Path, scores_file: Path = SCORES_FILE, design: str = "designed_out",
                model: str | None = None, only: list[str] | None = None) -> list[str]:
    """Write the numbers into scores_file. Returns the rows kept because the new number was worse.
    `only` (#37) limits the update to these metrics, for a small run that should not speak for the rest."""
    results_dir = Path(results_dir)
    rows = [json.loads(line) for line in (results_dir / "conversations.jsonl").read_text().splitlines()
            if line.strip()]
    models = sorted({r["model"] for r in rows})
    if model is None:
        if len(models) != 1:
            raise SystemExit(f"Several models in this run, pick one with --model: {models}")
        model = models[0]
    new = values_from(rows, model, design)
    if only is not None:
        new = {k: v for k, v in new.items() if k in only}
    current = parse(scores_file.read_text())
    kept, lines = [], []
    for line in scores_file.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        metric = cells[0] if cells else ""
        if metric in new and len(cells) >= 4:
            value, unit = new[metric]
            direction, old = current[metric]
            worse = old is not None and ((direction == "up" and value < old) or (direction == "down" and value > old))
            if worse:
                kept.append(f"{metric}: {old} kept, run gave {value}")
            else:
                source = f"{results_dir.as_posix()} ({model}, {design}; {unit})"
                shown = f"{value:.8f}".rstrip("0") if 0 < abs(value) < 0.001 else value
                line = f"| {metric} | {direction} | {shown} | {source} |"
        lines.append(line)
    scores_file.write_text("\n".join(lines) + "\n")
    return kept


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("results_dir")
    p.add_argument("--design", default="designed_out")
    p.add_argument("--model")
    p.add_argument("--file", default=str(SCORES_FILE))
    p.add_argument("--only", nargs="+", help="update only these metric names (default: every row)")
    a = p.parse_args(argv)
    for k in fill_scores(Path(a.results_dir), Path(a.file), a.design, a.model, a.only):
        print("kept (worse):", k)


if __name__ == "__main__":
    main()
