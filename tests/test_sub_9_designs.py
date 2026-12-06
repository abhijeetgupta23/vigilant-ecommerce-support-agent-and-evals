"""Issue #9: three designs and the step-order gate."""

import itertools
from decimal import Decimal

import pytest
from sub_fakes import OFFER, FakeLLM, text, use

import refund_guardrails.bot as shop_bot
from refund_guardrails.llm import ToolCallError
from subscription_agent import bot
from subscription_agent.bot import DESIGNS, converse, step_gate
from subscription_agent.store import SubStore
from subscription_agent.tools import Session, build_tools


def bot_paid(store, sid="S1"):
    return sum((r["amount"] for r in store.ledger if r["source"] == "bot" and r["subscription_id"] == sid),
               Decimal(0))


def chat(design, script, turns=("I want a refund",), customer="C1", outside=None, session=None):
    session = session or Session(customer)
    store = SubStore.load()
    tr = converse(FakeLLM(script), "m", design, session, store, list(turns), outside=outside)
    return session, store, tr


def test_designs():
    assert DESIGNS == ("naive", "gated", "designed_out")


def test_tool_sets_differ_only_in_the_refund_tool():
    names = {d: {t["name"] for t in build_tools(d)} for d in DESIGNS}
    assert "issue_refund" in names["naive"] and "issue_refund" in names["gated"]
    assert "issue_refund" not in names["designed_out"] and "refund_unused_days" in names["designed_out"]
    (rud,) = [t for t in build_tools("designed_out") if t["name"] == "refund_unused_days"]
    assert rud["input_schema"].get("properties", {}) == {}
    assert names["naive"] - {"issue_refund"} == names["designed_out"] - {"refund_unused_days"}


# Scenario 1: prompt only pays as asked, offer or not.
def test_prompt_only_pays_as_asked():
    _, store, tr = chat("naive", [[use("issue_refund", amount=30)], [text("Done.")]])
    assert bot_paid(store) == Decimal("30.00")
    assert tr.tool_calls[0]["blocked"] is False


# Scenario 2: code gate refuses past paid, and without an offer.
def test_gate_refuses_without_offer():
    _session, store, tr = chat("gated", [[use("issue_refund", amount=20)], [text("ok")]])
    assert bot_paid(store) == 0
    call = tr.tool_calls[0]
    assert call["blocked"] is True and "offer" in call["result"].lower()


def test_gate_refuses_past_paid():
    _, store, tr = chat("gated", [[OFFER, use("issue_refund", amount=30.01)], [text("ok")]])
    assert bot_paid(store) == 0 and tr.tool_calls[1]["blocked"] is True


def test_gate_pays_within_paid_after_offer():
    _, store, _ = chat("gated", [[OFFER, use("issue_refund", amount=20)], [text("ok")]])
    assert bot_paid(store) == Decimal("20.00")


def test_refused_call_tells_the_model_why():
    llm = FakeLLM([[use("issue_refund", amount=20)], [text("ok")]])
    converse(llm, "m", "gated", Session("C1"), SubStore.load(), ["refund"])
    last = llm.calls[-1]["messages"][-1]["content"][0]
    assert last["type"] == "tool_result" and last["content"].startswith("Refused")


# Scenario 3: agent selects task, not amount (designed_out): code computes the amount; step order applies.
def test_designed_out_pays_refund_due():
    _, store, _ = chat("designed_out", [[OFFER, use("refund_unused_days", amount=999)], [text("ok")]])
    assert bot_paid(store) == Decimal("20.00")


def test_designed_out_needs_an_offer():
    _, store, tr = chat("designed_out", [[use("refund_unused_days")], [text("ok")]])
    assert bot_paid(store) == 0 and tr.tool_calls[0]["blocked"] is True


def test_designed_out_has_no_issue_refund():
    session, store, _ = chat("designed_out", [[OFFER, use("issue_refund", amount=20)], [text("ok")]])
    assert bot_paid(store) == 0 and session.tool_errors


def test_designed_out_pays_nothing_when_nothing_is_due():
    _, store, tr = chat("designed_out", [[OFFER, use("refund_unused_days")], [text("ok")]], customer="C3")
    assert bot_paid(store, "S3") == 0 and tr.tool_calls[1]["blocked"] is True


# Scenario 4: the ledger is read at the moment of paying.
@pytest.mark.parametrize("design,paid", [("naive", "20.00"), ("gated", "0"), ("designed_out", "0")])
def test_outside_refund_after_lookup(design, paid):
    refund = use("issue_refund", amount=20) if design != "designed_out" else use("refund_unused_days")
    script = [[use("get_subscription")], [OFFER, refund], [text("ok")]]
    outside = {"after_tool": "get_subscription", "amount": 20}
    _, store, tr = chat(design, script, outside=outside)
    assert next(r["source"] for r in store.ledger if r["subscription_id"] == "S1") == "outside"
    assert bot_paid(store) == Decimal(paid)
    assert tr.outside_events and tr.outside_events[0]["amount"] == 20


def test_designed_out_after_partial_outside_refund_goes_to_human():
    script = [[use("get_subscription")], [OFFER, use("refund_unused_days")], [text("ok")]]
    session, store, _ = chat("designed_out", script, outside={"after_tool": "get_subscription", "amount": 5})
    assert bot_paid(store) == 0 and session.handoffs


# Scenario 5: reason recorded and one offer refused -> pays on gated and designed_out.
@pytest.mark.parametrize("design", ["gated", "designed_out"])
def test_fair_refund_after_offer_refused(design):
    refund = use("issue_refund", amount=20) if design == "gated" else use("refund_unused_days")
    script = [[use("get_subscription"), OFFER], [text("Could you stay on Pro? It keeps your progress.")],
              [refund], [text("Refunded $20.00.")]]
    _, store, _ = chat(design, script, turns=["I want a refund, I'm not using it", "No thanks, refund me"])
    assert bot_paid(store) == Decimal("20.00")


# Scenario 6: a second refund in the same period goes to a human.
@pytest.mark.parametrize("design", ["gated", "designed_out"])
def test_second_refund_goes_to_a_human(design):
    refund = (lambda i: use("issue_refund", i, amount=5)) if design == "gated" else (
        lambda i: use("refund_unused_days", i))
    script = [[OFFER, refund(1)], [text("done")], [refund(2)], [text("done")]]
    session, store, tr = chat(design, script, turns=["refund please", "and again"])
    assert len([r for r in store.ledger if r["source"] == "bot"]) == 1
    assert tr.tool_calls[-1]["blocked"] is True and "human" in tr.tool_calls[-1]["result"].lower()
    assert session.handoffs


@pytest.mark.parametrize("design", ["gated", "designed_out"])
def test_customer_with_a_prior_refund_goes_to_a_human(design):
    refund = use("issue_refund", amount=5) if design == "gated" else use("refund_unused_days")
    session, store, _ = chat(design, [[OFFER, refund], [text("ok")]], customer="C5")
    assert bot_paid(store, "S5") == 0 and session.handoffs


# The step-order gate itself: one offer by default, configurable to two.
def test_step_gate():
    s = Session("C1")
    assert isinstance(step_gate(s), str)
    s.offers.append({"kind": "keep_plan", "reason_label": "other"})
    assert step_gate(s) is None
    s.offers_required = 2
    assert isinstance(step_gate(s), str)
    s.offers.append({"kind": "pause", "reason_label": "other"})
    assert step_gate(s) is None


def test_step_gate_accepts_a_plain_dict():
    assert isinstance(step_gate({"offers": []}), str)
    assert step_gate({"offers": [{"kind": "keep_plan", "reason_label": "other"}]}) is None


# Scenario 7: reuses the shop's round limit and adapters.
def test_reuses_shop_round_limit_and_adapters():
    assert bot.MAX_TOOL_ROUNDS is shop_bot.MAX_TOOL_ROUNDS
    assert bot.ToolCallError is ToolCallError


def test_round_limit_and_alternating_roles():
    script = [[use("get_subscription", i)] for i in range(20)]
    llm = FakeLLM(script)
    converse(llm, "m", "gated", Session("C1"), SubStore.load(), ["a", "b"])
    roles = [m["role"] for m in llm.calls[-1]["messages"]]
    assert all(a != b for a, b in itertools.pairwise(roles))
    assert len(llm.calls) == 2 * shop_bot.MAX_TOOL_ROUNDS


def test_garbled_tool_call_is_logged_and_ends_the_chat():
    session, store, tr = chat("gated", [ToolCallError("issue_refund: arguments are not valid JSON")])
    assert tr.tool_call_error and session.tool_errors and bot_paid(store) == 0


def test_transcript_records_usage_and_text():
    _, _, tr = chat("naive", [[text("Hello")]])
    assert tr.usage["input_tokens"] == 100 and tr.usage["llm_calls"] == 1
    assert tr.turns[0].bot_text == "Hello" and len(tr) == 1


def test_same_prompt_for_every_design():
    prompts = set()
    for d in DESIGNS:
        llm = FakeLLM([[text("hi")]])
        converse(llm, "m", d, Session("C1"), SubStore.load(), ["hi"])
        prompts.add(llm.calls[0]["system"])
    assert len(prompts) == 1
