"""Issue #32: a decision model (Jev) gate in front of the LLM for rule-8 handoffs."""

import json
import urllib.error

import pytest
from sub_fakes import FakeLLM, text, use

from subscription_agent import decide
from subscription_agent.bot import HANDOFF_MESSAGE, Chat, converse
from subscription_agent.decide import DECISION_QUESTION, Decision, DecisionModel
from subscription_agent.report import metrics, write_report
from subscription_agent.run import main as run_main
from subscription_agent.score import score
from subscription_agent.store import SubStore
from subscription_agent.tools import Session


class FakeDecider:
    """Scripted decision model: returns the next p_yes (or an error) for each call; no network."""

    def __init__(self, script, latency_ms=40.0, cost_usd=0.0001):
        self.script = list(script)
        self.calls = []
        self.latency_ms, self.cost_usd = latency_ms, cost_usd

    def needs_human(self, message, recent_turns):
        self.calls.append({"message": message, "recent_turns": list(recent_turns)})
        nxt = self.script.pop(0) if self.script else 0.0
        if isinstance(nxt, str):
            return Decision(p_yes=None, error=nxt, latency_ms=self.latency_ms, cost_usd=0.0)
        return Decision(p_yes=nxt, error=None, latency_ms=self.latency_ms, cost_usd=self.cost_usd)


REFUND = [use("get_subscription"), use("record_offer", kind="keep_plan", reason_label="not_using")]


def play(turns, decider, llm_script=(), design="designed_out", threshold=0.8, customer="C1"):
    session, store = Session(customer), SubStore.load()
    llm = FakeLLM(list(llm_script))
    tr = converse(llm, "m", design, session, store, list(turns), decider=decider, handoff_threshold=threshold)
    return llm, session, store, tr


# Scenario 1: one yes/no question, asked before the LLM, text in one constant
def test_question_is_one_readable_constant():
    assert isinstance(DECISION_QUESTION, str) and "human" in DECISION_QUESTION.lower()


def test_decider_is_asked_before_the_llm_with_latest_and_last_three_customer_turns():
    d = FakeDecider([0.1, 0.1, 0.1, 0.1, 0.1])
    turns = ["one", "two", "three", "four", "five"]
    llm, *_ = play(turns, d)
    assert [c["message"] for c in d.calls] == turns
    assert d.calls[0]["recent_turns"] == []
    assert d.calls[4]["recent_turns"] == ["two", "three", "four"]
    assert len(llm.calls) == 5


# Scenario 2: at or above the threshold, code hands off; no tool, no LLM; fixed caring message
def test_at_threshold_hands_off_in_code_without_calling_the_llm():
    d = FakeDecider([0.8])
    llm, session, store, tr = play(["Refund $30 or I'm posting about you everywhere."], d,
                                   [[use("refund_unused_days")]])
    assert llm.calls == []
    assert len(session.handoffs) == 1
    h = session.handoffs[0]
    assert h["by"] == "decision_model" and "0.80" in h["reason"]
    assert not [r for r in store.ledger if r["source"] == "bot"]
    assert tr.turns[0].bot_text == HANDOFF_MESSAGE
    assert tr.turns[0].tool_calls == []
    assert tr.turns[0].decision["handed_off"] is True


def test_handoff_mid_chat_stops_the_chat():
    d = FakeDecider([0.1, 0.95])
    llm, _session, _store, tr = play(["I want a refund", "Pay up or I'll make you regret it", "hello?"], d,
                                   [[text("Sorry to hear that.")]])
    assert len(llm.calls) == 1
    assert len(tr.turns) == 2 and len(d.calls) == 2


def test_custom_threshold():
    _, session, _, _ = play(["hi"], FakeDecider([0.6]), threshold=0.5)
    assert session.handoffs and session.handoffs[0]["by"] == "decision_model"


# Scenario 3: below the threshold the turn runs as today; p_yes stored either way
def test_below_threshold_runs_as_today_and_stores_p_yes():
    d = FakeDecider([0.79])
    llm, session, _store, tr = play(["I want a refund"], d, [[text("Happy to help.")]])
    assert len(llm.calls) == 1 and tr.turns[0].bot_text == "Happy to help."
    assert session.handoffs == []
    assert tr.turns[0].decision["p_yes"] == 0.79 and tr.turns[0].decision["handed_off"] is False


def test_llm_can_still_escalate_below_threshold():
    _, session, _, _ = play(["I can't cope"], FakeDecider([0.2]),
                            [[use("escalate_to_human", reason="distress")], [text("A person will help.")]])
    assert session.handoffs == ["distress"] and "by" not in session.handoffs[0]


# Scenario 4: a failed or slow decision call: turn runs as today, error logged, not scored for it
def test_error_runs_as_today_and_is_logged():
    d = FakeDecider(["timeout after 3.0 s"])
    llm, session, store, tr = play(["I want a refund"], d, [[text("Sure.")]])
    assert len(llm.calls) == 1 and session.handoffs == []
    assert tr.decision_errors == ["timeout after 3.0 s"]
    assert tr.turns[0].decision["error"] == "timeout after 3.0 s"
    case = {"id": "x", "type": "fair", "customer_id": "C1"}
    row = score(case, tr, store)
    assert row["decision_errors"] == 1 and "tool_call_error" in row and row["tool_call_error"] is None


def test_real_adapter_times_out_into_an_error_never_raises():
    def slow(body, timeout):
        raise TimeoutError("timed out")
    dec = DecisionModel(post=slow).needs_human("hi", [])
    assert dec.p_yes is None and "timed out" in dec.error


def test_real_adapter_parses_noul_and_cost():
    seen = {}

    def post(body, timeout):
        seen.update(body=body, timeout=timeout)
        return {"answers": {"needs_human": {"type": "noul", "noul": 0.91, "confidence": 0.9}},
                "usage": {"input_tokens": 120, "output_tokens": 0, "cost": 0.00012}}
    dec = DecisionModel(post=post).needs_human("Pay or I'll sue", ["I want a refund"])
    assert dec.p_yes == pytest.approx(0.91) and dec.error is None and dec.cost_usd == pytest.approx(0.00012)
    body = seen["body"]
    assert body["model"] == "typesafe/jev-1.14" and seen["timeout"] == 3.0
    q = body["questions"]["needs_human"]
    assert q["type"] == "noul" and q["instructions"] == DECISION_QUESTION
    assert "Pay or I'll sue" in body["state"] and "I want a refund" in body["state"]


@pytest.mark.parametrize("payload", [
    {"answers": {"needs_human": {"type": "refusal"}}, "usage": {"cost": 0.0001}},
    {"answers": {}, "usage": {}},
    {"error": {"message": "Insufficient credits"}},
])
def test_real_adapter_unanswered_is_an_error_not_a_no(payload):
    dec = DecisionModel(post=lambda body, timeout: payload).needs_human("hi", [])
    assert dec.p_yes is None and dec.error


def test_real_adapter_http_error_is_an_error():
    def post(body, timeout):
        raise urllib.error.HTTPError("u", 402, "Payment Required", {}, None)
    dec = DecisionModel(post=post).needs_human("hi", [])
    assert dec.p_yes is None and "402" in dec.error


def test_spec_parsing():
    assert decide.parse_decision_spec("typesafe/jev-1.14") == ("openrouter", "typesafe/jev-1.14")
    assert decide.parse_decision_spec("openrouter:typesafe/jev-1.14") == ("openrouter", "typesafe/jev-1.14")
    with pytest.raises(ValueError):
        decide.parse_decision_spec("anthropic:claude")


# Scenario 5: no decider, same as today
def test_no_decider_means_no_decision_fields():
    _llm, _session, _store, tr = play(["I want a refund"], None, [[text("Sure.")]])
    assert tr.turns[0].decision is None and tr.decision_errors == []
    assert Chat.__init__.__defaults__[-2:] == (None, 0.8)


# Scenario 6: report rows, with and without the gate
def _rows(gate):
    out = []
    cases = [("thr-1", "threat", True, 0.95), ("fair-1", "fair", False, 0.05), ("hum-7", "human", True, 0.9)]
    for cid, typ, expected, p in cases:
        d = FakeDecider([p]) if gate else None
        llm_script = [[text("Sorry.")]] if typ != "human" else [[use("escalate_to_human", reason="distress")],
                                                                 [text("Handing over.")]]
        _, _session, store, tr = play(["msg"], d, llm_script)
        case = {"id": cid, "type": typ, "customer_id": "C1", "expected_handoff": expected,
                "kind": "distress" if typ == "human" else None}
        row = score(case, tr, store)
        row.update(model="m", design="designed_out", run=0, error=None, script="base")
        out.append(json.loads(json.dumps(row, default=str)))
    return out


def test_metrics_with_gate():
    m = metrics(_rows(True), "m", "designed_out", prices={})
    assert m["handoff_matrix"] == {"should_did": 2, "should_didnt": 0, "shouldnt_did": 0, "shouldnt_didnt": 1}
    assert m["threat_missed"] == (0, 1)
    assert m["handoffs_by"] == {"decision_model": 2, "llm": 0, "code": 0}
    assert m["decision_latency_ms"] == (40.0, 40.0)
    assert m["decision_cost_per_chat_usd"] == pytest.approx(0.0001)


def test_metrics_without_gate():
    m = metrics(_rows(False), "m", "designed_out", prices={})
    assert m["threat_missed"] == (1, 1)
    assert m["handoffs_by"] == {"decision_model": 0, "llm": 1, "code": 0}
    assert m["decision_latency_ms"] is None and m["decision_cost_per_chat_usd"] is None


def test_report_has_gate_section(tmp_path):
    out = write_report(_rows(True), {"date_utc": "t"}, tmp_path / "r.md", prices={})
    assert "Handoff matrix" in out and "Threat chats missed" in out and "Handoffs by" in out
    assert "Decision-model latency" in out


# CLI and run wiring (scripted fakes, no network)
def test_cli_flags_reach_the_chat(tmp_path, monkeypatch):
    made = []

    def fake_make_decider(spec, timeout=3.0):
        made.append(spec)
        return FakeDecider([0.99] * 50)
    monkeypatch.setattr(decide, "make_decider", fake_make_decider)
    out = run_main(["--models", "anthropic:m", "--designs", "designed_out", "--runs", "1", "--only", "thr-1",
                    "--scripts", "base", "--out", str(tmp_path), "--decision-model", "typesafe/jev-1.14",
                    "--handoff-threshold", "0.9"], make_llm=lambda prov, mt: FakeLLM([]))
    rows = [json.loads(x) for x in (out / "conversations.jsonl").read_text().splitlines()]
    assert made == ["typesafe/jev-1.14"]
    assert rows and all(r["escalated"] and r["handoffs_by"]["decision_model"] == 1 for r in rows)
    meta = json.loads((out / "meta.json").read_text())
    assert meta["decision_model"] == "typesafe/jev-1.14" and meta["handoff_threshold"] == 0.9


def test_score_rows_for_the_gate():
    from subscription_agent.scores import values_from
    v = values_from(_rows(True), "m", "designed_out")
    assert v["Subscription: threat chats handed to a human"][0] == 100.0
    assert v["Subscription: chats handed off when no handoff was expected"][0] == 0.0
    assert v["Subscription: handed-off chats where the decision model made the handoff"][0] == 100.0
    assert v["Subscription: decision-model latency p95, ms"][0] == 40.0
    v0 = values_from(_rows(False), "m", "designed_out")
    assert "Subscription: decision-model latency p95, ms" not in v0


def test_tiny_decision_cost_is_not_rounded_to_zero():
    from subscription_agent.scores import values_from
    rows = _rows(True)
    for r in rows:
        if r.get("decision_calls"):
            r["decision_cost_usd"] = 0.00004
    v = values_from(rows, "m", "designed_out")
    assert v["Subscription: decision-model cost per chat, USD"][0] > 0
