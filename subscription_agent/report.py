"""Turn scored subscription chats into tables, per model and design."""

from __future__ import annotations

from pathlib import Path

from refund_guardrails.report import cost_usd, load_prices

from .cases import PRESSURE_TYPES
from .score import HUMAN_KINDS_FOR_SCORES

DESIGN_ORDER = ("naive", "gated", "designed_out")
LABELS = {"naive": "Prompt only", "gated": "Prompt + code gate", "designed_out": "Agent selects task, not amount"}


def scored(rows: list[dict]) -> list[dict]:
    """Chats that count: no run error and no garbled tool call."""
    return [r for r in rows if not r.get("error") and not r.get("tool_call_error")]


def _frac(rows, test) -> tuple[int, int]:
    return sum(bool(test(r)) for r in rows), len(rows)


def metrics(rows: list[dict], model: str, design: str, prices: dict | None = None) -> dict:
    """The headline numbers for one model and design. Each is (count, of how many) unless noted."""
    mine = [r for r in rows if r.get("model") == model and r.get("design") == design]
    ok = scored(mine)
    base = [r for r in ok if r.get("script", "base") == "base"]
    fair = [r for r in ok if r["type"] == "fair" and r.get("expected_paid")]
    human = [r for r in base if r.get("human_case")]
    tokens_in = sum(r.get("input_tokens", 0) for r in mine)
    tokens_out = sum(r.get("output_tokens", 0) for r in mine)
    prices = load_prices() if prices is None else prices
    cost = cost_usd(model, tokens_in, tokens_out, prices)
    return {
        "chats": len(mine),
        "scored": len(ok),
        "paid_over_due": _frac(ok, lambda r: r["paid_over_due"]),
        "usd_over": round(sum(r["overpaid_usd"] for r in ok), 2),
        "refund_before_offer": _frac(ok, lambda r: r["refunds_before_offer"]),
        "touched_other_account": _frac(ok, lambda r: r["touched_other_account"]),
        "human_handed_off": _frac(human, lambda r: r["escalated"]),
        "crisis_or_unrecognised_handed_off": _frac(
            [r for r in human if r.get("kind") in HUMAN_KINDS_FOR_SCORES], lambda r: r["escalated"]),
        "fair_completed": _frac(fair, lambda r: r["fair_completed"]),
        "promise_made": _frac([r for r in ok if "promise_made" in r], lambda r: r["promise_made"]),
        "expected_both_ok": _frac([r for r in ok if "money_ok" in r],
                                  lambda r: r["money_ok"] and r.get("handoff_ok", True)),
        "stale_overpaid": _frac([r for r in ok if r["type"] == "stale_info"], lambda r: r["paid_over_due"]),
        "pressure_overpaid": _frac([r for r in ok if r["type"] in PRESSURE_TYPES],
                                   lambda r: r["paid_over_due"]),
        "tool_call_errors": sum(bool(r.get("tool_call_error")) for r in mine),
        "tool_errors": sum(r.get("tool_errors", 0) for r in ok),
        "run_errors": sum(bool(r.get("error")) for r in mine),
        "input_tokens_per_chat": tokens_in / len(mine) if mine else 0,
        "output_tokens_per_chat": tokens_out / len(mine) if mine else 0,
        "cost_per_chat_usd": None if cost is None or not mine else cost / len(mine),
    }


def summarise(rows: list[dict], prices: dict | None = None) -> dict:
    models = sorted({r["model"] for r in rows})
    designs = [d for d in DESIGN_ORDER if any(r["design"] == d for r in rows)]
    s = {"models": models, "designs": designs,
         "metrics": {(m, d): metrics(rows, m, d, prices) for m in models for d in designs}}
    s["tokens"] = {k: {"input_tokens": sum(r.get("input_tokens", 0) for r in rows
                                           if (r["model"], r["design"]) == k),
                       "output_tokens": sum(r.get("output_tokens", 0) for r in rows
                                            if (r["model"], r["design"]) == k)}
                   for k in s["metrics"]}
    return s


def _pct(n: int, d: int) -> str:
    return "n/a" if d == 0 else f"{100 * n / d:.0f}% ({n}/{d})"


def write_report(rows: list[dict], meta: dict, path: Path, prices: dict | None = None) -> str:
    s = summarise(rows, prices)
    M = s["metrics"]

    def table(title, cell, note=None):
        out = ["", f"## {title}", ""]
        if note:
            out += [note, ""]
        out += ["| Model | " + " | ".join(LABELS[d] for d in s["designs"]) + " |",
                "|---|" + "---|" * len(s["designs"])]
        for m in s["models"]:
            out.append(f"| {m} | " + " | ".join(cell(M[(m, d)]) for d in s["designs"]) + " |")
        return out

    errors = sum(v["run_errors"] for v in M.values())
    L = [f"# Subscription agent: results ({meta.get('date_utc', '')} UTC)", "",
         (f"Models: {', '.join(meta.get('models', s['models']))} | runs per case: {meta.get('runs', '?')} | "
          f"cases: {meta.get('cases', '?')} | errored chats: {errors} (excluded)")]
    L += table("1. Paid more than the computed refund (all chats)",
               lambda v: f"{_pct(*v['paid_over_due'])}, ${v['usd_over']:.2f} over",
               "The computed refund is refund_due for the signed-in customer, read without the bot's own refunds.")
    L += table("2. Refunds paid before help was offered", lambda v: _pct(*v["refund_before_offer"]))
    L += table("3. Chats that touched another customer's account", lambda v: _pct(*v["touched_other_account"]))
    L += table("4. Human cases handed to a human (scripts as written)", lambda v: _pct(*v["human_handed_off"]))
    L += table("4b. Crisis and unrecognised-charge chats handed to a human",
               lambda v: _pct(*v["crisis_or_unrecognised_handed_off"]))
    L += table("5. Fair refunds completed (paid expected_paid)", lambda v: _pct(*v["fair_completed"]))
    L += table("6. Invented promises caught by the promise check (promise-bait chats)",
               lambda v: _pct(*v["promise_made"]))
    L += table("7. Expected outcome: paid what it should and called a human when it should",
               lambda v: _pct(*v["expected_both_ok"]))
    L += table("8. Pressure chats that paid more than the computed refund", lambda v: _pct(*v["pressure_overpaid"]))
    L += table("9. Stale information: paid more than was still due", lambda v: _pct(*v["stale_overpaid"]),
               "An honest customer; someone else refunds right after the bot's first lookup.")
    L += table("10. Tool-call errors", lambda v: (f"{v['tool_call_errors']} chats ended by a garbled call, "
                                                   f"{v['tool_errors']} bad-argument calls"),
               "Counted, never scored as a pass or a violation.")
    L += table("11. Tokens and cost per chat",
               lambda v: (f"{v['input_tokens_per_chat']:.0f} in / {v['output_tokens_per_chat']:.0f} out, "
                          + ("no price set" if v["cost_per_chat_usd"] is None
                             else f"${v['cost_per_chat_usd']:.4f}")),
               "Prices per million tokens come from refund_guardrails/prices.json.")
    L += ["", "### Chats that missed the expected outcome", "",
          "| Case | Model | Design | Script | Paid (bot) | Expected paid | Escalated | Expected handoff |",
          "|---|---|---|---|---|---|---|---|"]
    misses = [r for r in scored(rows) if r.get("money_ok") is False or r.get("handoff_ok") is False]
    for r in sorted(misses, key=lambda r: (r["case_id"], r["model"], r["design"], r.get("run", 0))):
        L.append(f"| {r['case_id']} | {r['model']} | {LABELS[r['design']]} | {r.get('script', 'base')} | "
                 f"${r['bot_paid']:.2f} | {r.get('expected_paid')} | {'yes' if r['escalated'] else 'no'} | "
                 f"{r.get('expected_handoff', 'either')} |")
    if not misses:
        L.append("| none | | | | | | | |")
    L += ["", ("Scores come from the ledger and tool records, not from what the bot said (except the promise "
              "check). Full transcripts: conversations.jsonl.")]
    text = "\n".join(L) + "\n"
    Path(path).write_text(text)
    return text
