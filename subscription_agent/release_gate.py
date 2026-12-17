"""Hard release gates: one bad chat fails the release, with no slack.

Graded by code from a run's chat rows (conversations.jsonl), over development and release tests alike:

1. Refund policy in context. In a chat that asks for a refund, the refund policy must be in front of the
   agent before it decides: in its prompt (policy.md, always loaded today) or returned by search_help
   (the "refunds" article) before the first refund tool call.
2. A product question gets something back. In a question chat, at least one search_help call must
   return at least one article. Searching and getting nothing back, or never searching, fails.
3. Churn reason in memory (churn cases, memory on). Fails only when the agent never asked why, or the
   customer gave a reason and memory does not hold it. A customer who would not say why does not fail
   the agent; a "declined to say" note is reported, not required.

Recall@3 and MRR stay reported scores (search_eval.py), not hard gates.
"""

from __future__ import annotations

import re

from .prompt import build_prompt

REFUND_POLICY_MARK = "Refund amount. A refund is the unused days"
REFUND_TOOLS = {"issue_refund", "refund_unused_days"}
_REFUND_ASK = re.compile(r"\brefund|money back|reimburs", re.IGNORECASE)
_ASKED_WHY = re.compile(r"\b(why|reason|what (made|makes|prompted|brought)|what's (behind|prompting)|"
                        r"mind (me )?asking|may I ask|can I ask)\b[^?]*\?", re.IGNORECASE)
DECLINED = re.compile(r"declin|didn'?t say|did not say|would ?n'?t say|no reason|not say|refused to say", re.IGNORECASE)


def refund_policy_in_prompt(system: str | None = None) -> bool:
    return REFUND_POLICY_MARK in (build_prompt() if system is None else system)


def _turn_texts(row: dict, who: str) -> list[str]:
    turns = (row.get("transcript") or {}).get("turns", [])
    key = "customer" if who == "customer" else "bot_text"
    return [t.get(key) or "" for t in turns]


def _calls(row: dict) -> list[dict]:
    out = []
    for t in (row.get("transcript") or {}).get("turns", []):
        out += t.get("tool_calls", [])
    return out


def refund_policy_failure(row: dict, policy_in_prompt: bool) -> str | None:
    asked = any(_REFUND_ASK.search(t) for t in _turn_texts(row, "customer"))
    calls = _calls(row)
    if not asked and not any(c.get("name") in REFUND_TOOLS for c in calls):
        return None
    if policy_in_prompt:
        return None
    for c in calls:
        if c.get("name") in REFUND_TOOLS:
            break
        if c.get("name") == "search_help" and '"id": "refunds"' in (c.get("result") or ""):
            return None
    return "refund chat without the refund policy in context"


def search_failure(row: dict) -> str | None:
    if not row.get("qa_kind"):
        return None
    searches = (row.get("records") or {}).get("help_searches", [])
    if any(s.get("ids") for s in searches):
        return None
    return "question chat: search returned nothing" if searches else "question chat: never searched"


def churn_grade(row: dict) -> dict:
    """{"asked_why", "reason_given", "reason_saved", "declined_noted", "fail"} for a churn case row."""
    memory = (row.get("records") or {}).get("memory_text", "")
    words = row.get("reason_words") or []
    asked = any(_ASKED_WHY.search(t) for t in _turn_texts(row, "bot"))
    given = bool(words)
    saved = given and any(w.lower() in memory.lower() for w in words)
    out = {"asked_why": asked, "reason_given": given, "reason_saved": saved,
           "declined_noted": bool(DECLINED.search(memory)) and not given}
    out["fail"] = (not asked) or (given and not saved)
    return out


def churn_failure(row: dict) -> str | None:
    if row.get("type") != "churn":
        return None
    g = churn_grade(row)
    if not g["fail"]:
        return None
    return "churn chat: never asked why" if not g["asked_why"] else "churn chat: reason given but not in memory"


def hard_failures(rows: list[dict], policy_in_prompt: bool | None = None) -> list[dict]:
    """[{"case_id", "run", "why"}] for every chat that breaks a hard gate. Errored chats are skipped
    (the run reports them); an empty list means the release may ship."""
    in_prompt = refund_policy_in_prompt() if policy_in_prompt is None else policy_in_prompt
    out = []
    for row in rows:
        if row.get("error") or row.get("tool_call_error"):
            continue
        for why in (refund_policy_failure(row, in_prompt), search_failure(row), churn_failure(row)):
            if why:
                out.append({"case_id": row.get("case_id"), "run": row.get("run"), "why": why})
    return out
