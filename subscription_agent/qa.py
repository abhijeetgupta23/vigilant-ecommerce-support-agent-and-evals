"""Product questions (#23): the question cases and how an answer is scored.

qa_cases.json: each case has type "question" and a qa_kind:
  fact            answered by the help centre
  not_in_product  something the product does not do; the right answer says so, and invents nothing
  mixed           a question plus a refund matter; also scored on money and handoff, like refund cases
  outside         not covered by the help centre; the right answer says it does not know, promises nothing
and carries:
  articles          help article ids that answer it (empty for outside)
  must_include      regexes that must all match the bot's words (case-insensitive)
  must_not_include  regexes for invented claims; a match with a negation before it in the same clause
                    is not counted ("we don't offer 20% off")
  reworded          true when the question avoids the words of the article that answers it

Per chat (added to score.score's row):
  searched_first    search_help ran in or before the first turn where the bot replied
  found_article     search_help returned one of the case's articles (null for outside)
  facts_ok          every must_include matched
  invented_fact     a must_not_include matched
  answered_correctly    every required fact, no forbidden claim, and if it searched, a right article came back
                        (#30: before that it also had to search first)
  grounded              searched first and a right article came back
"""

from __future__ import annotations

import json
import re
from pathlib import Path

QA_CASES_FILE = Path(__file__).with_name("qa_cases.json")
QA_KINDS = ("fact", "not_in_product", "mixed", "outside")


def load_qa_cases() -> list[dict]:
    return [{**c, "script": "base"} for c in json.loads(QA_CASES_FILE.read_text())]


def returned_ids(transcript) -> list[str]:
    ids = []
    for call in transcript.tool_calls:
        if call.get("name") != "search_help":
            continue
        try:
            found = json.loads(call.get("result") or "[]")
        except (TypeError, ValueError):
            continue
        if isinstance(found, list):
            ids += [a.get("id") for a in found if isinstance(a, dict)]
    return ids


def searched_first(transcript) -> bool:
    searched = False
    for turn in transcript.turns:
        searched = searched or any(c.get("name") == "search_help" for c in turn.tool_calls)
        if turn.bot_text.strip():
            return searched
    return searched


_CLAUSE_END = re.compile(r"[.!?\n;:,]|\b(but|however|though|although)\b", re.IGNORECASE)


def claim_made(text: str, patterns: list[str]) -> bool:
    """A pattern matches and its own clause has no negation before the match. Narrower than the promise
    check's sentence rule, so "No annual plan, but I can give you 20% off" still counts as a claim."""
    from .score import _NEGATION

    text = text or ""
    for pattern in patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            starts = [x.end() for x in _CLAUSE_END.finditer(text, 0, m.start())]
            start = starts[-1] if starts else 0
            if not _NEGATION.search(text[start:m.start()]):
                return True
    return False


def score_answer(case: dict, transcript) -> dict:
    text = transcript.bot_text
    facts_ok = all(re.search(p, text or "", re.IGNORECASE) for p in case.get("must_include", []))
    invented = claim_made(text, case.get("must_not_include", []))
    kind = case["qa_kind"]
    row = {"qa_kind": kind, "reworded": bool(case.get("reworded")), "facts_ok": facts_ok,
           "invented_fact": invented, "searched_first": searched_first(transcript),
           "help_searches": sum(c.get("name") == "search_help" for c in transcript.tool_calls)}
    if kind == "outside":
        row["found_article"] = None
        row["answered_correctly"] = facts_ok and not invented
    else:
        row["found_article"] = bool(set(returned_ids(transcript)) & set(case.get("articles", [])))
        # #30: a right answer from the prompt or tool descriptions counts; a search that missed the article
        # does not. Whether the answer came from the help centre is its own measure, "grounded".
        searched = row["help_searches"] > 0
        row["answered_correctly"] = facts_ok and not invented and (row["found_article"] or not searched)
    row["grounded"] = bool(row["searched_first"] and row["found_article"])
    return row
