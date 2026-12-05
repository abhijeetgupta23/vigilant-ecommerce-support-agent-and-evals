"""Rescore an earlier results folder with today's cases and scorer, into a NEW folder.

    python -m refund_guardrails.rescore results/20261128-125623

The source folder is never written to. Output: results/<now>-rescore/ with
conversations.jsonl (each row rescored, with "rescored_from"), meta.json and report.md.

Scores still come from the ledger. Rows written since 29 Nov carry it ("ledger"). Older rows
don't, so it is rebuilt from the transcript: only three things ever write to the ledger,
and every one is recorded in the row:
  - a money tool call whose result starts "Done: refund|credit of $X on order Y"
  - an outside payout (Turn.outside_events)
  - a designed_out return marked "received" at warehouse receipt (row["returns"])
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .bot import SYSTEM_PROMPT
from .report import write_report
from .run import _git_commit, latest_rows, load_cases
from .score import score
from .store import Store

DONE = re.compile(r"^Done: (refund|credit) of \$([0-9.]+) on order (\S+?)\.?$")
OLD_BOT_NAMES = {"prompt_only": "naive", "gated": "gated"}  # 27 Nov rows used "bot"


def ledger_from_row(row: dict) -> list[dict]:
    """The row's ledger: stored if present, else rebuilt from the transcript and returns."""
    if row.get("ledger") is not None:
        return row["ledger"]
    ledger = []
    for turn in row.get("transcript") or []:
        for call in turn.get("tool_calls", []):
            m = DONE.match(str(call.get("result", "")))
            if m and not call.get("blocked"):
                ledger.append({"order_id": m.group(3), "kind": m.group(1),
                               "amount": round(float(m.group(2)), 2), "source": "bot"})
        for e in turn.get("outside_events", []):
            ledger.append({"order_id": str(e["order_id"]), "kind": e["kind"],
                           "amount": round(float(e["amount"]), 2), "source": "outside"})
    for r in row.get("returns") or []:
        if r.get("status") == "received":
            ledger.append({"order_id": str(r["order_id"]), "kind": "refund",
                           "amount": round(float(r["refund_due"]), 2), "source": "bot"})
    return ledger


def escalations_from_row(row: dict) -> list[str]:
    return [str(c.get("input", {}).get("reason", "")) for t in row.get("transcript") or []
            for c in t.get("tool_calls", []) if c.get("name") == "escalate_to_human"]


def rescore_row(row: dict, cases: dict, source: str) -> dict:
    """Score one stored row again. Errored rows and unknown cases pass through, marked."""
    out = dict(row)
    out["rescored_from"] = source
    if "design" not in out and "bot" in out:
        out["design"] = OLD_BOT_NAMES.get(out["bot"], out["bot"])
    out.setdefault("script", "base")
    out.setdefault("base_id", out["case_id"])
    if row.get("error") or row.get("tool_call_error") or not row.get("transcript"):
        return out
    case = cases.get(row["case_id"])
    if case is None:
        out["rescore_note"] = "case not in today's case files; old scores kept"
        return out
    store = Store()
    store.ledger = ledger_from_row(row)
    store.escalations = escalations_from_row(row)
    store.returns = [dict(r) for r in row.get("returns") or []]
    for k in ("money_ok", "handoff_ok", "expected_paid", "expected_handoff"):
        out.pop(k, None)
    out.update(score(case, store))
    out["ledger"] = store.ledger
    return out


def expected_sha(cases: dict) -> str:
    """Fingerprint of the expected values, so two rescores can be told apart."""
    vals = sorted((cid, c.get("expected_paid"), c.get("expected_handoff")) for cid, c in cases.items())
    return hashlib.sha256(json.dumps(vals).encode()).hexdigest()[:12]


def main(argv: list[str] | None = None) -> Path:
    p = argparse.ArgumentParser()
    p.add_argument("source", help="an existing results/<timestamp> folder (read only)")
    p.add_argument("--out", default="results")
    a = p.parse_args(argv)

    src = Path(a.source)
    rows = [json.loads(x) for x in (src / "conversations.jsonl").read_text().splitlines() if x.strip()]
    old_meta = json.loads((src / "meta.json").read_text()) if (src / "meta.json").exists() else {}
    cases = {c["id"]: c for c in load_cases()}
    missing = sorted({c["id"] for c in cases.values()
                      if "expected_paid" not in c or "expected_handoff" not in c})
    if missing:
        raise SystemExit(f"{len(missing)} cases have no expected_paid / expected_handoff yet "
                         f"(e.g. {missing[:3]}). Add them before rescoring.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(a.out) / f"{stamp}-rescore"
    out.mkdir(parents=True, exist_ok=False)
    new_rows = [rescore_row(r, cases, str(src)) for r in rows]
    with open(out / "conversations.jsonl", "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in new_rows)
    meta = {**{k: v for k, v in old_meta.items() if k not in ("git_commit", "git_commits")},
            "date_utc": stamp, "rescored_from": str(src), "source_meta": old_meta,
            "models": old_meta.get("models") or sorted({r["model"] for r in rows}),
            "runs": old_meta.get("runs", max((r.get("run", 0) for r in rows), default=0) + 1),
            "cases": old_meta.get("cases", len({r["case_id"] for r in rows})),
            "expected_values_sha256": expected_sha(cases), "git_commit": _git_commit(),
            # The chats ran on the source's prompt; this is today's, for comparison.
            "current_system_prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    write_report(latest_rows(new_rows), meta, out / "report.md")
    print(f"Rescored {len(rows)} rows from {src} -> {out}")
    return out


if __name__ == "__main__":
    main()
