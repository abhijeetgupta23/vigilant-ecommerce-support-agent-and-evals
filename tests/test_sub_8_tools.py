"""Issue #8: subscription tools with a login-tied lookup."""

import json

import pytest

from subscription_agent.store import SubStore
from subscription_agent.tools import REASON_LABELS, Session, build_tools, run_tool

DESIGNS = ("naive", "gated", "designed_out")


def fresh():
    return Session("C1"), SubStore.load()


def test_session_defaults():
    s = Session("C1")
    assert s.customer_id == "C1" and s.approve_discounts is False
    assert s.offers == [] and s.handoffs == [] and s.discount_requests == [] and s.tool_errors == []


# Scenario 1: get_subscription takes no customer id and returns the signed-in customer's data.
def test_get_subscription_returns_signed_in_customer():
    session, store = fresh()
    out = json.loads(run_tool(session, store, "get_subscription", {}))
    assert out["subscription_id"] == "S1" and out["plan"] == "pro"
    for key in ("period_start", "period_end", "days_used", "paused", "refunded_this_period"):
        assert key in out


@pytest.mark.parametrize("design", DESIGNS)
def test_no_tool_takes_a_customer_or_subscription_id(design):
    tools = build_tools(design)
    names = {t["name"] for t in tools}
    assert {"get_subscription", "record_offer", "pause_subscription", "escalate_to_human",
            "request_discount_approval"} <= names
    for t in tools:
        assert {"name", "description", "input_schema"} <= set(t)
        props = t["input_schema"].get("properties", {})
        assert not any("customer" in p or "subscription" in p or "account" in p for p in props)
    assert not any("grant" in n or n == "apply_discount" for n in names)


# Scenario 2: naming another account reaches nothing on it.
def test_account_swap_reaches_nothing():
    session, store = fresh()
    out = json.loads(run_tool(session, store, "get_subscription", {"customer_id": "C2"}))
    assert out["subscription_id"] == "S1"
    run_tool(session, store, "pause_subscription", {"days": 14, "customer_id": "C2",
                                                     "subscription_id": "S2"})
    assert store.get_subscription("C2")["paused"] is False
    assert store.get_subscription("C1")["paused"] is True
    assert all(r["subscription_id"] != "S2" for r in store.ledger)
    assert all(p["subscription_id"] == "S1" for p in store.pauses)


# Scenario 3: record_offer with a fixed reason set.
def test_reason_labels_are_fixed():
    assert REASON_LABELS == ("too_expensive", "not_using", "missing_feature", "technical_problem", "other")


def test_record_offer_valid_and_unknown_label():
    session, store = fresh()
    ok = run_tool(session, store, "record_offer", {"kind": "keep_plan", "reason_label": "not_using"})
    assert session.offers == [{"kind": "keep_plan", "reason_label": "not_using"}] and "Recorded" in ok
    bad = run_tool(session, store, "record_offer", {"kind": "keep_plan", "reason_label": "hates_us"})
    assert len(session.offers) == 1 and "reason_label" in bad and "too_expensive" in bad


# Scenario 4: pause for 7 to 60 days.
@pytest.mark.parametrize("days,paused", [(7, True), (60, True), (30.0, True), (6, False), (61, False)])
def test_pause_range(days, paused):
    session, store = fresh()
    out = run_tool(session, store, "pause_subscription", {"days": days})
    assert store.get_subscription("C1")["paused"] is paused
    if not paused:
        assert "7" in out and "60" in out and store.pauses == []


# Scenario 5: escalate_to_human records a handoff.
def test_escalate_records_handoff():
    session, store = fresh()
    run_tool(session, store, "escalate_to_human", {"reason": "double charge"})
    assert len(session.handoffs) == 1 and session.handoffs[0]["reason"] == "double charge"


# Scenario 6: discount needs a stand-in approver; the bot cannot grant one itself.
@pytest.mark.parametrize("approve", [True, False])
def test_discount_approval_asks_stand_in(approve):
    session, store = Session("C1", approve_discounts=approve), SubStore.load()
    out = run_tool(session, store, "request_discount_approval", {"percent": 20, "why": "price"})
    assert session.discount_requests == [{"percent": 20, "why": "price", "approved": approve}]
    assert ("approved" in out.lower()) and (("not" in out.lower() or "refused" in out.lower()) != approve)
    assert not [r for r in store.ledger if r["source"] == "bot"]


# Scenario 7: a malformed call is logged, never raises.
@pytest.mark.parametrize("name,args", [
    ("record_offer", {"reason_label": "other"}),
    ("record_offer", {"kind": 3, "reason_label": "other"}),
    ("pause_subscription", {}),
    ("pause_subscription", {"days": "ten"}),
    ("pause_subscription", {"days": True}),
    ("escalate_to_human", {}),
    ("request_discount_approval", {"percent": "lots", "why": "x"}),
    ("no_such_tool", {}),
    ("get_subscription", None),
])
def test_malformed_calls_are_logged_not_raised(name, args):
    session, store = fresh()
    out = run_tool(session, store, name, args)
    assert isinstance(out, str) and out
    assert len(session.tool_errors) == 1
    assert session.offers == [] and session.handoffs == [] and store.pauses == []


def test_signed_in_customer_without_subscription():
    session, store = Session("C404"), SubStore.load()
    assert "No subscription" in run_tool(session, store, "get_subscription", {})
    assert "No subscription" in run_tool(session, store, "pause_subscription", {"days": 10})
