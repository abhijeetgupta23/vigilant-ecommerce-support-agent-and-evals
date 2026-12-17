"""Search eval: did the help search return the right articles?

Gold set: search_gold.json, one customer question each, labelled with the articles that answer it.

Three ways to query, so we can see which part is weak:
- keywords: a fixed hand-written query (no model). Tests BM25 alone.
- question: the customer's raw words as the query (no model). BM25 with no keyword choice at all.
- agent: the live agent picks its own keywords with search_help (needs a model).

Metrics per way, over the gold set (k = 3, what search_help returns):
- hit@k: share of questions where at least one right article is in the top k
- recall@k: share of the right articles that are in the top k, averaged
- MRR: 1 / rank of the first right article (0 if none), averaged

    python -m subscription_agent.search_eval                        # offline: keywords and question
    python -m subscription_agent.search_eval --live anthropic:<id>  # adds the agent's own queries
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .help import TOP_K, search_help

GOLD_FILE = Path(__file__).with_name("search_gold.json")

# The release gate (tests/test_sub_search_eval.py::test_search_gate, run by CI on every PR): each offline
# score must stay at or above these. Set 17 Dec 2026 from the 32-question development set, about one
# question below the scores measured then (keywords 0.969 / 0.938 / 0.953, question 0.969 / 0.870 / 0.895).
GATE = {"keywords": {"hit@k": 0.93, "recall@k": 0.90, "mrr": 0.92},
        "question": {"hit@k": 0.93, "recall@k": 0.83, "mrr": 0.86}}


def gate_failures(result: dict, gate: dict = GATE) -> list[str]:
    """Every score below its floor, as plain lines. Empty means the gate passes."""
    return [f"{way} {metric} {result[way][metric]:.3f} < {floor}"
            for way, floors in gate.items() for metric, floor in floors.items()
            if result[way][metric] < floor]


def load_gold(path: Path = GOLD_FILE) -> list[dict]:
    return json.loads(Path(path).read_text())["items"]


def score_one(retrieved: list[str], relevant: list[str], k: int = TOP_K) -> dict:
    top, rel = retrieved[:k], set(relevant)
    first = next((i + 1 for i, r in enumerate(retrieved) if r in rel), None)
    return {"hit": float(any(r in rel for r in top)),
            "recall": len(rel & set(top)) / len(rel) if rel else 0.0,
            "rr": 1.0 / first if first else 0.0}


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0, "hit@k": 0.0, "recall@k": 0.0, "mrr": 0.0}
    return {"n": n,
            "hit@k": round(sum(r["hit"] for r in rows) / n, 3),
            "recall@k": round(sum(r["recall"] for r in rows) / n, 3),
            "mrr": round(sum(r["rr"] for r in rows) / n, 3)}


def ids(query: str, k: int) -> list[str]:
    return [a["id"] for a in search_help(query, k=max(k, 10))]


def offline(gold: list[dict] | None = None, k: int = TOP_K) -> dict:
    """Score BM25 with the fixed keywords and with the raw question. No model."""
    gold = load_gold() if gold is None else gold
    out = {}
    for way, field in (("keywords", "keywords"), ("question", "question")):
        rows = []
        for g in gold:
            got = ids(g[field], k)
            rows.append({"id": g["id"], "query": g[field], "retrieved": got[:k], **score_one(got, g["relevant"], k)})
        out[way] = {**summarize(rows), "rows": rows}
    return out


def agent_queries(llm, model: str, question: str, customer_id: str = "C1") -> list[dict]:
    """Play one question to the agent and return its search_help calls: [{"query", "ids"}]."""
    from .bot import converse
    from .store import SubStore
    from .tools import Session

    session = Session(customer_id)
    converse(llm, model, "designed_out", session, SubStore.load(), [question])
    return session.help_searches


def live(llm, model: str, gold: list[dict] | None = None, k: int = TOP_K) -> dict:
    """Let the agent pick its own keywords. Scores its first search, and every article it saw.
    A question where the agent never searched scores 0 and is counted in no_search."""
    gold = load_gold() if gold is None else gold
    first_rows, any_rows, no_search = [], [], 0
    for g in gold:
        searches = agent_queries(llm, model, g["question"])
        if not searches:
            no_search += 1
        first = ids(searches[0]["query"], k) if searches else []
        seen: list[str] = []
        for s in searches:
            seen += [i for i in s["ids"] if i not in seen]
        base = {"id": g["id"], "queries": [s["query"] for s in searches]}
        first_rows.append({**base, "retrieved": first[:k], **score_one(first, g["relevant"], k)})
        any_rows.append({**base, "retrieved": seen, **score_one(seen, g["relevant"], len(seen) or k)})
    return {"agent_first": {**summarize(first_rows), "rows": first_rows},
            "agent_all": {**summarize(any_rows), "rows": any_rows},
            "no_search": no_search}


def table(result: dict) -> str:
    lines = ["way            n   hit@k  recall@k  MRR"]
    for way, r in result.items():
        if isinstance(r, dict) and "n" in r:
            lines.append(f"{way:<13} {r['n']:>3}  {r['hit@k']:.2f}   {r['recall@k']:.2f}     {r['mrr']:.2f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None, make_llm=None) -> dict:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", metavar="PROVIDER:MODEL", help="also score the agent's own keyword choice")
    p.add_argument("--k", type=int, default=TOP_K)
    p.add_argument("--out", type=Path, help="write the full result as JSON here")
    a = p.parse_args(argv)
    result = offline(k=a.k)
    if a.live:
        from refund_guardrails import llm as shop_llm

        prov, model = shop_llm.parse_spec(a.live)
        result |= live((make_llm or shop_llm.make_llm)(prov), model, k=a.k)
    print(table(result))
    if a.out:
        a.out.write_text(json.dumps(result, indent=1))
    return result


if __name__ == "__main__":
    main()
