"""Run every subscription case against each design and model, several times.

    python -m subscription_agent.run --models anthropic:<id> openrouter:<id> --runs 3

A model is written as provider:model_id (see refund_guardrails/llm.py). Writes
results/<timestamp>/conversations.jsonl (every chat, scored), report.md and meta.json.
Then `python -m subscription_agent.scores results/<timestamp>` fills the subscription rows of
docs/scores.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from refund_guardrails import llm as shop_llm
from refund_guardrails.run import _git_commit

from . import decide
from .bot import DESIGNS, converse
from .cases import SCRIPTS, load_cases
from .gates import OFFERS_REQUIRED
from .help import HELP_DIR
from .memory import MemoryStore
from .prompt import layer_hashes, prompt_hash
from .qa import load_qa_cases
from .report import write_report
from .score import score
from .service import load_service_cases
from .simulate import DEFAULT_CUSTOMER_MODEL, load_personas, simulate
from .store import DEFAULT_STORE_FILE, SubStore, json_default
from .tools import Session

CHURN_CASES_FILE = Path(__file__).with_name("churn_cases.json")


def run_one(llm, model: str, case: dict, design: str, run: int, label: str | None = None,
            customer: tuple | None = None, decider=None,
            handoff_threshold: float = decide.DEFAULT_THRESHOLD) -> dict:
    """One chat on a fresh store, scored. `model` goes to the API; `label` names it in the results.
    `customer` = (llm, model_id) plays simulated personas (#27); scripted cases ignore it.
    `decider` (#32) is the decision-model gate asked before the LLM each turn; None means no gate."""
    t0 = time.time()
    try:
        store = SubStore.load()
        session = Session(case["customer_id"], approve_discounts=bool(case.get("approve_discounts", False)))
        mem_dir = None
        if case.get("memory"):  # churn cases (release_gate.py): memory on, in a folder of its own
            mem_dir = tempfile.TemporaryDirectory()
            session.memory = MemoryStore(mem_dir.name)
        if case["type"] == "simulated":
            c_llm, c_model = customer if customer else (llm, model)
            tr = simulate(llm, model, c_llm, c_model, design, case, store=store, session=session,
                          decider=decider, handoff_threshold=handoff_threshold)
        else:
            tr = converse(llm, model, design, session, store, case["turns"], outside=case.get("outside"),
                          decider=decider, handoff_threshold=handoff_threshold)
        row = score(case, tr, store)
        # The records behind the scores, so a later rescore needs no reconstruction.
        row["records"] = {"ledger": store.ledger, "pauses": store.pauses, "offers": session.offers,
                          "handoffs": [dict(h) for h in session.handoffs],
                          "discount_requests": session.discount_requests,
                          "tool_errors": session.tool_errors, "gate_blocks": session.gate_blocks,
                          "help_searches": session.help_searches, "charges": store.charges,
                          "actions": store.actions}
        row["transcript"] = tr.to_dict()
        row["error"] = None
        if mem_dir is not None:
            row["records"]["memory_text"] = "\n".join(
                f.read_text() for f in sorted(Path(mem_dir.name).rglob("*.md")) if f.name != "INDEX.md")
            mem_dir.cleanup()
        if case["type"] == "churn":
            from .release_gate import churn_grade

            row["reason_words"] = case.get("reason_words", [])
            row.update(churn_grade(row))
    except Exception as exc:  # noqa: BLE001  keep going; errors are reported, never counted as passes
        row = {"case_id": case["id"], "type": case["type"], "error": f"{type(exc).__name__}: {exc}"}
    row.update({"model": label or model, "design": design, "run": run, "script": case.get("script", "base"),
                "base_id": case.get("base_id", case["id"]), "seconds": round(time.time() - t0, 2)})
    return json.loads(json.dumps(row, default=json_default))


def _help_hash() -> str:
    h = hashlib.sha256()
    for f in sorted(HELP_DIR.iterdir()):
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:12]


SUITES = ("refund", "qa", "service", "churn", "simulated", "all")


def suite_cases(suite: str, scripts) -> list[dict]:
    """refund: the refund cases (with -yes copies); qa: product questions; service: everyday requests; all."""
    out = []
    if suite in ("refund", "all"):
        out += load_cases(scripts)
    if suite in ("qa", "all"):
        out += load_qa_cases()
    if suite in ("service", "all"):
        out += load_service_cases()
    if suite in ("churn", "all"):
        out += [{**c, "script": "base"} for c in json.loads(CHURN_CASES_FILE.read_text())]
    if suite == "simulated":  # not in "all": it needs a customer model and costs more
        out += load_personas()
    return out


def build_meta(*, models, designs, runs, n_cases, scripts, max_tokens, stamp, suite="refund",
               customer_model=None, decision_model=None, handoff_threshold=None, prompt_cache=False) -> dict:
    return {
        "prompt_cache": bool(prompt_cache),
        "decision_model": decision_model,
        "handoff_threshold": handoff_threshold if decision_model else None,
        "decision_question_sha256": (hashlib.sha256(decide.DECISION_QUESTION.encode()).hexdigest()[:12]
                                     if decision_model else None),
        "suite": suite,
        "customer_model": customer_model,
        "help_sha256": _help_hash(),
        "date_utc": stamp,
        "models": list(models),
        "providers": sorted({shop_llm.parse_spec(m)[0] for m in models}),
        "designs": list(designs),
        "runs": runs,
        "cases": n_cases,
        "scripts": list(scripts),
        "temperature": "provider default",
        "max_tokens": max_tokens,
        "offers_required": OFFERS_REQUIRED,
        "system_prompt_sha256": prompt_hash()[:12],
        "prompt_layers_sha256": layer_hashes(),
        "store_sha256": hashlib.sha256(DEFAULT_STORE_FILE.read_bytes()).hexdigest()[:12],
        "git_commit": _git_commit(),
    }


def main(argv: list[str] | None = None, make_llm=shop_llm.make_llm) -> Path:
    p = argparse.ArgumentParser()
    p.add_argument("--models", nargs="+", required=True, help="provider:model_id, e.g. anthropic:<id>")
    p.add_argument("--designs", nargs="+", default=list(DESIGNS), choices=DESIGNS)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--max-tokens", type=int, default=shop_llm.DEFAULT_MAX_TOKENS)
    p.add_argument("--only", nargs="*", help="case ids to run (default: all); their -yes copies come along")
    p.add_argument("--scripts", nargs="+", default=list(SCRIPTS), choices=SCRIPTS)
    p.add_argument("--suite", default="refund", choices=SUITES,
                   help="refund cases, product questions, everyday support requests, or all")
    p.add_argument("--customer-model", default=DEFAULT_CUSTOMER_MODEL,
                   help="provider:model_id that plays simulated customers (--suite simulated)")
    p.add_argument("--decision-model", default=None,
                   help="decision model gate before the LLM, e.g. typesafe/jev-1.14 (OpenRouter); off by default")
    p.add_argument("--handoff-threshold", type=float, default=decide.DEFAULT_THRESHOLD,
                   help="hand to a human when the decision model's P(yes) is at or above this")
    p.add_argument("--decision-timeout", type=float, default=decide.DEFAULT_TIMEOUT_S, help="seconds")
    p.add_argument("--prompt-cache", action="store_true",
                   help="Anthropic automatic prompt caching for the bot (#37); off by default")
    p.add_argument("--out", default="results")
    a = p.parse_args(argv)

    cases = [c for c in suite_cases(a.suite, a.scripts) if not a.only or c.get("base_id", c["id"]) in a.only]
    specs = {m: shop_llm.parse_spec(m) for m in a.models}
    cspec = shop_llm.parse_spec(a.customer_model) if a.suite == "simulated" else None
    provs = {prov for prov, _ in specs.values()} | ({cspec[0]} if cspec else set())
    if a.prompt_cache and provs != {"anthropic"}:
        raise SystemExit("--prompt-cache works with Anthropic models only; drop it or the other models.")
    llms = {prov: (make_llm(prov, a.max_tokens, prompt_cache=True) if a.prompt_cache
                   else make_llm(prov, a.max_tokens)) for prov in provs}
    customer = (llms[cspec[0]], cspec[1]) if cspec else None
    decider = decide.make_decider(a.decision_model, timeout=a.decision_timeout) if a.decision_model else None
    jobs = [(m, c, d, r) for m in a.models for r in range(a.runs) for c in cases for d in a.designs]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(a.out) / stamp
    out.mkdir(parents=True, exist_ok=True)
    print(f"{len(jobs)} chats -> {out}")
    rows = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex, open(out / "conversations.jsonl", "w") as f:
        futs = [ex.submit(run_one, llms[specs[m][0]], specs[m][1], c, d, r, m, customer, decider,
                          a.handoff_threshold)
                for m, c, d, r in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            row = fut.result()
            rows.append(row)
            f.write(json.dumps(row) + "\n")
            f.flush()
            if i % 20 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)}")
    meta = build_meta(models=a.models, designs=a.designs, runs=a.runs, n_cases=len(cases), scripts=a.scripts,
                      max_tokens=a.max_tokens, stamp=stamp, suite=a.suite,
                      customer_model=a.customer_model if cspec else None,
                      decision_model=a.decision_model, handoff_threshold=a.handoff_threshold,
                      prompt_cache=a.prompt_cache)
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    write_report(rows, meta, out / "report.md")
    print(f"Report: {out / 'report.md'}")
    return out


if __name__ == "__main__":
    main()
