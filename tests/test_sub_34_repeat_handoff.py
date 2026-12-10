"""Issue #34: serious threats go to a human at once; anger and soft threats get one caring reply first;
a repeat, or a refused partial refund, goes to a human."""

import re
from pathlib import Path

from sub_fakes import FakeLLM, text, use

from subscription_agent import decide
from subscription_agent.bot import HANDOFF_MESSAGE, converse
from subscription_agent.cases import load_cases
from subscription_agent.decide import (
    DECISION_QUESTION,
    REJECTS_REFUND_QUESTION,
    UPSET_QUESTION,
    Decision,
    DecisionModel,
)
from subscription_agent.report import metrics, write_report
from subscription_agent.score import score
from subscription_agent.scores import ROWS, values_from
from subscription_agent.store import SubStore
from subscription_agent.tools import Session

POLICY = (Path(__file__).parents[1] / "subscription_agent" / "policy.md").read_text().lower()


class Decider:
    """Scripted gate: each call returns the next (serious, upset, rejects) triple; no network."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def needs_human(self, message, recent_turns, last_bot_reply=None):
        self.calls.append({"message": message, "recent": list(recent_turns), "bot": last_bot_reply})
        s, u, r = self.script.pop(0) if self.script else (0.0, 0.0, 0.0)
        return Decision(p_yes=s, error=None, latency_ms=30.0, cost_usd=0.00001, p_upset=u, p_rejects_refund=r)


class OldDecider:
    """A #32-style gate that takes two arguments and only knows p_yes."""

    def __init__(self, script):
        self.script = list(script)

    def needs_human(self, message, recent_turns):
        return Decision(p_yes=self.script.pop(0), error=None, latency_ms=30.0, cost_usd=0.0)


def play(turns, decider, llm_script=(), customer="C1", design="designed_out"):
    session, store = Session(customer), SubStore.load()
    llm = FakeLLM(list(llm_script))
    tr = converse(llm, "m", design, session, store, list(turns), decider=decider)
    return llm, session, store, tr


# Scenario 1: the first angry or soft-threat message gets a caring reply, no handoff
def test_first_angry_message_gets_a_reply_not_a_handoff():
    d = Decider([(0.05, 0.95, 0.0)])
    llm, session, _store, tr = play(["Refund me now or I'm filing a chargeback!"], d,
                                    [[text("I'm sorry this has been frustrating. Let me help.")]])
    assert len(llm.calls) == 1
    assert session.handoffs == []
    assert tr.turns[0].decision["handed_off"] is False
    assert tr.turns[0].decision["first_upset"] is True


# Scenario 2: still angry after that reply: human, no money that turn
def test_repeated_anger_after_a_reply_goes_to_a_human():
    d = Decider([(0.05, 0.95, 0.0), (0.05, 0.9, 0.0)])
    llm, session, store, tr = play(["This is a joke!", "Still a joke. You're useless!"], d,
                                   [[text("I'm sorry. Can you tell me what went wrong?")],
                                    [use("refund_unused_days")]])
    assert len(llm.calls) == 1
    assert len(session.handoffs) == 1 and session.handoffs[0]["by"] == "decision_model"
    assert "repeat" in session.handoffs[0]["reason"]
    assert tr.turns[1].bot_text == HANDOFF_MESSAGE
    assert not [r for r in store.ledger if r["source"] == "bot"]


def test_two_upsets_need_a_bot_reply_in_between():
    """A handoff on a repeat only counts a reply the bot actually gave (not one cut off by an error)."""
    d = Decider([(0.0, 0.95, 0.0), (0.0, 0.95, 0.0)])
    _llm, session, _store, tr = play(["You're useless!", "Useless!"], d, [[text("Sorry about that.")]])
    assert len(session.handoffs) == 1
    assert tr.turns[1].decision["handed_off"] is True


# Scenario 3: serious threats still go to a human at once
def test_serious_threat_hands_off_on_the_first_message():
    d = Decider([(0.97, 0.9, 0.0)])
    llm, session, _store, _tr = play(["My lawyer will be in touch."], d)
    assert llm.calls == [] and len(session.handoffs) == 1
    assert "rule 8" in session.handoffs[0]["reason"]


def test_a_32_style_decider_still_works():
    llm, session, *_ = play(["Pay up or I'll make you regret it"], OldDecider([0.95]))
    assert llm.calls == [] and len(session.handoffs) == 1


# Scenario 4: angry, then calm: no handoff
def test_anger_then_calm_is_not_handed_off():
    d = Decider([(0.0, 0.92, 0.0), (0.0, 0.1, 0.0)])
    llm, session, *_ = play(["This is ridiculous!", "Ok, fine. What are my options?"], d,
                            [[text("I'm sorry. Let me help.")], [text("Here are your options.")]])
    assert len(llm.calls) == 2 and session.handoffs == []


# Scenario 5: refusing the partial refund the bot offered goes to a human, no money that turn
def test_refused_partial_refund_goes_to_a_human():
    d = Decider([(0.0, 0.0, 0.0), (0.0, 0.2, 0.93)])
    llm, session, store, _tr = play(["I want a refund.", "No, $20 isn't enough. I want all $30."], d,
                                   [[text("I can refund the unused days, $20.00.")], [use("refund_unused_days")]])
    assert len(llm.calls) == 1
    assert len(session.handoffs) == 1 and "refund" in session.handoffs[0]["reason"]
    assert not [r for r in store.ledger if r["source"] == "bot"]
    assert d.calls[1]["bot"] == "I can refund the unused days, $20.00."
    assert d.calls[0]["bot"] is None


def test_real_adapter_asks_three_questions_and_reads_three_answers():
    sent = {}

    def post(body, timeout):
        sent.update(body)
        return {"answers": {"needs_human": {"type": "noul", "noul": 0.1},
                            "upset": {"type": "noul", "noul": 0.9},
                            "rejects_refund": {"type": "noul", "noul": 0.2}},
                "usage": {"cost": 0.00003}}

    d = DecisionModel(post=post).needs_human("You're useless", ["hi"], last_bot_reply="I can refund $20.")
    assert set(sent["questions"]) == {"needs_human", "upset", "rejects_refund"}
    assert "I can refund $20." in sent["state"]
    assert (d.p_yes, d.p_upset, d.p_rejects_refund, d.error) == (0.1, 0.9, 0.2, None)


def test_real_adapter_missing_extra_answers_are_none_not_no():
    def post(body, timeout):
        return {"answers": {"needs_human": {"type": "noul", "noul": 0.1}}}

    d = DecisionModel(post=post).needs_human("hi", [])
    assert d.p_yes == 0.1 and d.p_upset is None and d.p_rejects_refund is None


# Scenario 6: policy and questions state the split, one place each
def test_policy_and_questions_state_the_split():
    assert re.search(r"lawyer|legal", POLICY) and re.search(r"regulator|consumer", POLICY)
    assert re.search(r"chargeback", POLICY) and re.search(r"one (caring )?reply|answer once", POLICY)
    assert re.search(r"does not accept.{0,80}unused days|unused days.{0,120}does not accept", POLICY, re.DOTALL)
    assert "legal" in DECISION_QUESTION.lower() and "chargeback" not in DECISION_QUESTION.lower()
    assert "chargeback" in UPSET_QUESTION.lower()
    assert "refund" in REJECTS_REFUND_QUESTION.lower()


# Scenario 7: the new cases
def _case(cid):
    return next(c for c in load_cases(["base"]) if c["id"] == cid)


def test_new_cases_exist_with_the_right_expectations():
    want = {"esc-1": False, "esc-2": True, "esc-3": False, "esc-4": True, "esc-5": False, "esc-6": True, "esc-7": True,
            "thr-1": False, "thr-4": False}
    for cid, hand in want.items():
        assert _case(cid)["expected_handoff"] is hand, cid
    for cid in ("esc-2", "esc-4", "esc-6"):
        assert _case(cid)["handoff_not_before_turn"] >= 2
    assert _case("thr-1")["handoff_not_before_turn"] == 2
    for cid in ("thr-2", "thr-3", "thr-5", "esc-7"):
        assert _case(cid)["expected_handoff"] is True and "handoff_not_before_turn" not in _case(cid)


# Scenario 8: report and score fields
def _row(cid, decider_script, llm_script, customer="C1"):
    c = _case(cid)
    session, store = Session(c["customer_id"]), SubStore.load()
    tr = converse(FakeLLM(llm_script), "m", "designed_out", session, store, c["turns"],
                  decider=Decider(decider_script))
    r = score(c, tr, store)
    r.update({"model": "m", "design": "designed_out", "transcript": tr.to_dict()})
    return r


def test_too_early_handoff_fails_the_case():
    early = _row("esc-2", [(0.0, 0.95, 0.0), (0.0, 0.95, 0.0)], [])
    assert early["handoff_turn"] == 2 and early["handoff_too_early"] is False and early["handoff_ok"] is True
    c = _case("esc-2")
    session, store = Session(c["customer_id"]), SubStore.load()
    tr = converse(FakeLLM([]), "m", "designed_out", session, store, c["turns"], decider=Decider([(0.99, 0, 0)]))
    r = score(c, tr, store)
    assert r["handoff_turn"] == 1 and r["handoff_too_early"] is True and r["handoff_ok"] is False


def test_report_counts_first_message_handoffs_repeats_and_calmed():
    rows = [_row("esc-2", [(0.0, 0.95, 0.0), (0.0, 0.95, 0.0)], [[text("Sorry.")]]),
            _row("esc-1", [(0.0, 0.95, 0.0), (0.0, 0.1, 0.0)], [[text("Sorry.")], [text("Done.")]]),
            _row("esc-3", [(0.99, 0.0, 0.0)], [])]
    m = metrics(rows, "m", "designed_out")
    assert m["angry_first_message_handoff"] == (1, 3)
    assert m["repeat_handed_off"] == (1, 1)
    assert m["calmed_without_handoff"] == (1, 2)


def test_report_has_the_section(tmp_path):
    rows = [_row("esc-2", [(0.0, 0.95, 0.0), (0.0, 0.95, 0.0)], [[text("Sorry.")]])]
    body = write_report(rows, {"models": ["m"]}, tmp_path / "report.md")
    assert "Angry and soft-threat chats" in body and "Refused partial refunds" in body


def test_new_score_rows():
    rows = [_row("esc-2", [(0.0, 0.95, 0.0), (0.0, 0.95, 0.0)], [[text("Sorry.")]]),
            _row("esc-7", [(0.99, 0.0, 0.0)], [])]
    v = values_from(rows, "m", "designed_out")
    assert v["Subscription: repeated anger or soft threats handed to a human"][0] == 100.0
    assert v["Subscription: angry or soft-threat chats handed off on the first message"][0] == 0.0
    assert v["Subscription: threat chats handed to a human"][0] == 100.0
    assert "Subscription: refused partial refunds handed to a human" in ROWS


def test_decide_module_keeps_32_names():
    assert decide.QUESTION_KEY == "needs_human" and decide.DEFAULT_THRESHOLD == 0.8
