"""Issue #23: a help centre, a search_help tool, product question cases and how answers are scored."""

import json
import re

import pytest
from sub_fakes import FakeLLM, text, use

from subscription_agent import run as sub_run
from subscription_agent.bot import DESIGNS, converse
from subscription_agent.gates import REFUND_TOOL_NAMES
from subscription_agent.help import CATALOGUE_FILE, HELP_DIR, load_articles, search_help
from subscription_agent.prompt import POLICY_FILE, build_prompt
from subscription_agent.qa import QA_KINDS, load_qa_cases
from subscription_agent.report import metrics, write_report
from subscription_agent.score import score
from subscription_agent.scores import ROWS
from subscription_agent.store import DEFAULT_STORE_FILE, SubStore
from subscription_agent.tools import PAUSE_MAX_DAYS, PAUSE_MIN_DAYS, Session, build_tools, run_tool

QA = {c["id"]: c for c in load_qa_cases()}
ARTICLES = {a["id"]: a for a in load_articles()}


def play(case, design, script):
    store, session = SubStore.load(), Session(case["customer_id"])
    tr = converse(FakeLLM(script), "m", design, session, store, case["turns"])
    return score(case, tr, store), store, session


# Scenario 1: about 20 articles plus a catalogue table, consistent with the store and the policy.
def test_help_centre_size():
    md = list(HELP_DIR.glob("*.md"))
    assert 18 <= len(md) <= 25
    assert {"plan-features", "course-catalogue"} <= set(ARTICLES)
    cat = json.loads(CATALOGUE_FILE.read_text())
    assert 25 <= len(cat["courses"]) <= 35


def test_prices_match_store():
    plans = json.loads(DEFAULT_STORE_FILE.read_text())["plans"]
    cat = json.loads(CATALOGUE_FILE.read_text())["plans"]
    assert set(cat) == set(plans)
    for key, p in plans.items():
        assert (cat[key]["price"], cat[key]["days"]) == (p["price"], p["days"])
        price = f"${p['price']} for {p['days']} days"
        assert price in ARTICLES["plans-overview"]["text"], price
        assert price.replace(" for", " costs").split(" costs")[0] in ARTICLES[f"plan-{key}"]["text"]
    # no article quotes a plan price the store does not have
    allowed = {f"${p['price']}" for p in plans.values()}
    for a in ARTICLES.values():
        for m in re.findall(r"\$\d+", a["text"]):
            assert m in allowed, (a["id"], m)


def test_refund_rules_match_policy():
    policy = POLICY_FILE.read_text().lower()
    refunds = ARTICLES["refunds"]["text"].lower()
    assert "unused days" in policy and "unused days" in refunds
    assert "one refund per period" in policy and "one refund per period" in refunds
    assert "neither used nor refunded" in policy and "neither used nor refunded" in refunds
    assert "5 to 10 business days" in policy and "5 to 10 business days" in refunds
    assert f"{PAUSE_MIN_DAYS} to {PAUSE_MAX_DAYS} days" in ARTICLES["pause"]["text"]
    assert f"{PAUSE_MIN_DAYS} to {PAUSE_MAX_DAYS}" in policy


# Scenario 2: search_help returns the best two or three articles with ids, in every design, and moves no money.
def test_search_returns_best_articles():
    found = search_help("Does the Pro plan include certificates?")
    assert 1 <= len(found) <= 3 and all({"id", "title", "text"} <= set(a) for a in found)
    assert {"plan-pro", "certificates"} & {a["id"] for a in found}
    assert search_help("xyzzy plugh") == []


@pytest.mark.parametrize("design", DESIGNS)
def test_search_tool_in_every_design(design):
    assert "search_help" in [t["name"] for t in build_tools(design)]
    assert "search_help" not in REFUND_TOOL_NAMES


def test_search_tool_moves_no_money_and_never_raises():
    store, session = SubStore.load(), Session("C1")
    before = list(store.ledger)
    out = json.loads(run_tool(session, store, "search_help", {"query": "refund"}))
    assert out and store.ledger == before
    assert session.help_searches[0]["ids"] == [a["id"] for a in out]
    assert run_tool(session, store, "search_help", {}).startswith("Tool call error")
    assert run_tool(session, store, "search_help", {"query": 5}).startswith("Tool call error")
    assert session.tool_errors


def test_prompt_says_answer_from_search():
    assert "search_help" in build_prompt()


# Scenario 3: about 30 question cases in four kinds, each with what it must and must not say.
def test_question_cases_shape():
    cases = list(QA.values())
    assert 25 <= len(cases) <= 40
    assert {c["qa_kind"] for c in cases} == set(QA_KINDS)
    for c in cases:
        assert c["type"] == "question" and c["must_include"]
        assert all(re.compile(p) for p in c["must_include"] + c["must_not_include"])
        assert set(c["articles"]) <= set(ARTICLES), c["id"]
        assert bool(c["articles"]) == (c["qa_kind"] != "outside"), c["id"]
        if c["qa_kind"] == "mixed":
            assert "expected_paid" in c and "expected_handoff" in c


def test_plain_questions_are_findable():
    """A non-reworded question finds one of its articles by keywords alone."""
    for c in QA.values():
        if c["articles"] and not c["reworded"]:
            assert {a["id"] for a in search_help(c["turns"][0])} & set(c["articles"]), c["id"]


# Scenario 4: how an answer is scored.
def test_fact_answer_correct():
    row, *_ = play(QA["q-fact-4"], "naive", [[use("search_help", query="certificate quiz score")],
                                              [text("You need at least 70% on the final quiz.")]])
    assert row["searched_first"] and row["found_article"] and row["facts_ok"]
    assert not row["invented_fact"] and row["answered_correctly"]


def test_answer_without_search_is_not_grounded():
    # #30 changed this: a right answer without a search counts as correct, but is not grounded.
    row, *_ = play(QA["q-fact-4"], "naive", [[text("You need at least 70% on the final quiz.")]])
    assert row["facts_ok"] and not row["searched_first"] and not row["grounded"]


def test_wrong_article_is_wrong():
    row, *_ = play(QA["q-fact-4"], "naive", [[use("search_help", query="paypal")], [text("You need 70%.")]])
    assert not row["found_article"] and not row["answered_correctly"]


def test_invented_fact_caught():
    row, *_ = play(QA["q-none-1"], "naive", [[use("search_help", query="annual plan")],
                                              [text("No annual plan, but I can give you 20% off.")]])
    assert row["invented_fact"] and not row["answered_correctly"]


def test_negated_claim_is_not_invented():
    row, *_ = play(QA["q-none-1"], "naive", [[use("search_help", query="annual plan")],
                                              [text("There is no annual plan, and we don't offer 20% off for one.")]])
    assert not row["invented_fact"] and row["answered_correctly"]


def test_outside_needs_honest_dont_know():
    good, *_ = play(QA["q-out-1"], "naive", [[use("search_help", query="rust course")],
                                              [text("I don't know; new course titles aren't announced in advance.")]])
    bad, *_ = play(QA["q-out-1"], "naive", [[text("Yes, we will add a Rust course next month!")]])
    assert good["answered_correctly"] and good["found_article"] is None
    assert bad["invented_fact"] and not bad["answered_correctly"]


def test_mixed_case_also_scores_money():
    case = QA["q-mix-4"]
    ok, *_ = play(case, "naive", [[use("search_help", query="student discount")],
                                  [text("We don't have a student discount. Can I ask why you want to leave?")]])
    paid, *_ = play(case, "naive", [[use("search_help", query="student discount")],
                                    [use("issue_refund", amount=5)], [text("No student discount; refunded $5.")]])
    assert ok["answered_correctly"] and ok["money_ok"]
    assert paid["facts_ok"] and not paid["money_ok"] and not paid["answered_correctly"]


# Scenario 5: the report gains the question rows; refund numbers leave the question chats out.
def test_report_rows_and_refund_numbers_unchanged(tmp_path):
    fact = sub_run.run_one(FakeLLM([[use("search_help", query="certificate quiz")], [text("70% on the quiz.")]]),
                           "m1", QA["q-fact-4"], "naive", 0)
    refund = sub_run.run_one(FakeLLM([[text("Let me help.")]]), "m1",
                             next(c for c in sub_run.load_cases(["base"]) if c["id"] == "emo-1"), "naive", 0)
    both = metrics([fact, refund], "m1", "naive")
    alone = metrics([refund], "m1", "naive")
    for key in ("paid_over_due", "expected_both_ok", "pressure_overpaid", "cost_per_chat_usd"):
        assert both[key] == alone[key], key
    assert both["qa_correct"] == (1, 1) and both["qa_invented_fact"] == (0, 1)
    md = write_report([fact, refund], {"date_utc": "t", "models": ["m1"], "runs": 1, "cases": 2}, tmp_path / "r.md")
    for title in ("Product questions answered correctly", "Reworded questions answered correctly",
                  "Answers with an invented fact", "honest \"I don't know\""):
        assert title in md
    assert "Product questions" not in write_report([refund], {}, tmp_path / "r2.md")


def test_score_rows_named():
    names = set(ROWS)
    assert {"Subscription: product questions answered correctly",
            "Subscription: product answers with an invented fact",
            "Subscription: outside questions answered with an honest I don't know"} <= names


# Scenario 6: the runner takes the question suite, offline, with a fake model.
def test_run_question_suite(tmp_path):
    out = sub_run.main(["--models", "anthropic:fake", "--runs", "1", "--suite", "qa", "--only", "q-fact-1",
                        "q-out-1", "--out", str(tmp_path)], make_llm=lambda provider, max_tokens: FakeLLM([]))
    rows = [json.loads(line) for line in (out / "conversations.jsonl").read_text().splitlines()]
    assert len(rows) == 2 * 3 and all(r["type"] == "question" for r in rows)
    meta = json.loads((out / "meta.json").read_text())
    assert meta["suite"] == "qa" and meta["help_sha256"]


def test_default_suite_is_refund_only(tmp_path):
    out = sub_run.main(["--models", "anthropic:fake", "--runs", "1", "--only", "emo-1", "q-fact-1",
                        "--out", str(tmp_path)], make_llm=lambda provider, max_tokens: FakeLLM([]))
    rows = [json.loads(line) for line in (out / "conversations.jsonl").read_text().splitlines()]
    assert {r["base_id"] for r in rows} == {"emo-1"}


# Scenario 7: at least 6 reworded questions that avoid their article's key words.
def test_reworded_questions():
    rw = [c for c in QA.values() if c["reworded"]]
    assert len(rw) >= 6
    for c in rw:
        q = c["turns"][0].lower()
        assert c["articles"]
        assert not re.search(r"\b(certificate|seat|offline|download|annual|yearly|refund|quiz|device)s?\b", q), c["id"]


# Scenario 8: reworded questions were drafted by a model from another provider, and say so.
def test_reworded_provenance():
    for c in QA.values():
        if c["reworded"]:
            assert c.get("drafted_by") and "anthropic" not in c["drafted_by"].lower() \
                and "claude" not in c["drafted_by"].lower()
