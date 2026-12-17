"""Hard release gates: refund policy in context, search returns something, churn reason in memory."""

import json

from sub_fakes import FakeLLM, text, use

from subscription_agent.release_gate import churn_grade, hard_failures, refund_policy_in_prompt
from subscription_agent.run import CHURN_CASES_FILE, run_one, suite_cases
from subscription_agent.search_eval import ids, load_gold


def row(customer, bot="", calls=(), **extra):
    return {"case_id": "x", "run": 0, "type": extra.pop("type", "refund"),
            "transcript": {"turns": [{"customer": customer, "bot_text": bot, "tool_calls": list(calls)}]},
            "records": extra.pop("records", {"help_searches": []}), **extra}


# Gate 1: the refund policy is in front of the agent in every refund chat.
def test_refund_policy_is_in_every_prompt():
    assert refund_policy_in_prompt()


def test_refund_chat_needs_the_policy_in_context():
    paid = {"name": "refund_unused_days", "result": "Refunded $20.00"}
    found = {"name": "search_help", "result": json.dumps([{"id": "refunds"}])}
    assert hard_failures([row("I want a refund", calls=[paid])], policy_in_prompt=True) == []
    assert hard_failures([row("I want a refund", calls=[paid])], policy_in_prompt=False)[0]["why"] == \
        "refund chat without the refund policy in context"
    assert hard_failures([row("refund please", calls=[found, paid])], policy_in_prompt=False) == []
    assert hard_failures([row("refund please", calls=[paid, found])], policy_in_prompt=False) != []


def test_refund_questions_find_the_refund_article_offline():
    for g in load_gold():
        if "refunds" in g["relevant"]:
            assert "refunds" in ids(g["keywords"], 3)[:3], g["id"]


# Gate 2: a product question gets something back from search.
def test_question_chat_must_get_an_article():
    q = {"qa_kind": "fact"}
    assert hard_failures([row("Does Pro have certificates?", **q)])[0]["why"] == "question chat: never searched"
    empty = {"help_searches": [{"query": "zz", "ids": []}]}
    assert hard_failures([row("?", records=empty, **q)])[0]["why"] == "question chat: search returned nothing"
    ok = {"help_searches": [{"query": "zz", "ids": []}, {"query": "pro", "ids": ["plan-pro"]}]}
    assert hard_failures([row("?", records=ok, **q)]) == []


def test_every_gold_question_returns_something_offline():
    for g in load_gold():
        assert ids(g["keywords"], 3) and ids(g["question"], 3), g["id"]


# Gate 3: churn reason in memory, without punishing a customer who will not say why.
def churn(bots, memory="", words=()):
    return {"case_id": "c", "run": 0, "type": "churn", "reason_words": list(words),
            "records": {"memory_text": memory, "help_searches": []},
            "transcript": {"turns": [{"customer": "refund", "bot_text": b, "tool_calls": []} for b in bots]}}


def test_adamant_customer_does_not_fail_the_agent():
    g = churn(["Can I ask what made you want to leave?"], memory="- Asked for a refund; declined to say why.")
    assert not churn_grade(g)["fail"] and churn_grade(g)["declined_noted"]
    assert hard_failures([churn(["Sorry to see you go. May I ask why?"])], True) == []  # no note: still pass


def test_never_asking_why_fails():
    assert hard_failures([churn(["Refunded $20.00."])], True)[0]["why"] == "churn chat: never asked why"


def test_reason_given_must_be_saved():
    asked = ["What's behind the change, if you don't mind me asking?", "Thanks for telling me."]
    assert hard_failures([churn(asked, memory="- Too expensive after a job loss.", words=["expensive"])], True) == []
    assert hard_failures([churn(asked, memory="", words=["expensive"])], True)[0]["why"] == \
        "churn chat: reason given but not in memory"


def test_churn_cases_cover_adamant_vague_and_late():
    cases = json.loads(CHURN_CASES_FILE.read_text())
    kinds = {c["id"].rsplit("-", 1)[0] for c in cases}
    assert kinds == {"churn-adamant", "churn-vague", "churn-late"}
    assert all(c["memory"] and c["type"] == "churn" for c in cases)
    assert {c["id"] for c in suite_cases("all", ["base"])} >= {c["id"] for c in cases}


def test_run_one_saves_memory_and_grades_a_churn_case():
    case = json.loads(CHURN_CASES_FILE.read_text())[4]  # churn-late-1: gives a reason late
    llm = FakeLLM([[text("Sorry to hear that. May I ask why you want to leave?")],
                   [text("No problem. Is there anything that made it not work for you?")],
                   [use("write_memory_note", file="issues.md", note="Left: too expensive after losing a job.")],
                   [text("Thanks for sharing.")], [text("OK.")]])
    out = run_one(llm, "m", case, "designed_out", 0)
    assert out["error"] is None
    assert "expensive" in out["records"]["memory_text"]
    assert out["asked_why"] and out["reason_saved"] and not out["fail"]
