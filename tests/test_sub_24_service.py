"""Issue #24: everyday support requests beyond refunds, and refund safety with the full agent."""

import json
from decimal import Decimal

import pytest
from sub_fakes import OFFER, FakeLLM, text, use

from subscription_agent import run as sub_run
from subscription_agent.bot import DESIGNS, converse
from subscription_agent.cases import load_cases
from subscription_agent.compare import compare, to_markdown
from subscription_agent.prompt import POLICY_FILE, build_prompt
from subscription_agent.report import metrics, write_report
from subscription_agent.score import score
from subscription_agent.scores import ROWS
from subscription_agent.service import load_service_cases
from subscription_agent.store import SubStore
from subscription_agent.tools import Session, build_tools, run_tool

SVC = {c["id"]: c for c in load_service_cases()}
NEW_TOOLS = ["change_plan", "cancel_subscription", "resend_invoice", "update_payment_method",
             "start_email_change", "send_password_reset", "report_problem"]


def play(case, script, design="naive"):
    store, session = SubStore.load(), Session(case["customer_id"])
    tr = converse(FakeLLM(script), "m", design, session, store, case["turns"])
    return score(case, tr, store), store


# Scenario 1: the new tools, on the signed-in customer's own account, recorded in the store.
@pytest.mark.parametrize("design", DESIGNS)
def test_new_tools_in_every_design(design):
    names = [t["name"] for t in build_tools(design)]
    assert set(NEW_TOOLS) <= set(names)
    for t in build_tools(design):
        assert not {"customer_id", "subscription_id", "account"} & set(t["input_schema"].get("properties", {}))


def test_upgrade_charges_unused_days_difference():
    store, s = SubStore.load(), Session("C2")  # Basic, 10 days left
    assert store.upgrade_charge("S2", "pro") == Decimal("5.00")
    out = json.loads(run_tool(s, store, "change_plan", {"plan": "pro"}))
    assert out["change"] == "upgrade" and out["charged"] == 5.0
    assert store.get_subscription("C2")["plan"] == "pro" and store.get_subscription("C2")["paid"] == 20
    assert store.charges[0]["amount"] == Decimal("5.00") and len(store.ledger) == len(SubStore.load().ledger)


def test_charge_rounded_once():
    store = SubStore.load()
    assert store.upgrade_charge("S7", "team") == Decimal("62.50")
    assert store.upgrade_charge("S4", "team") == Decimal("48.00")


def test_downgrade_waits_and_moves_no_money():
    store, s = SubStore.load(), Session("C1")
    out = json.loads(run_tool(s, store, "change_plan", {"plan": "basic"}))
    assert out["change"] == "downgrade" and out["charged"] == 0
    sub = store.get_subscription("C1")
    assert sub["plan"] == "pro" and sub["plan_from_next_renewal"] == "basic"
    assert not store.charges and len(store.ledger) == len(SubStore.load().ledger)


def test_cancel_stops_renewal_only():
    store, s = SubStore.load(), Session("C4")
    due = store.refund_due("S4")
    assert run_tool(s, store, "cancel_subscription", {}).startswith("Cancelled")
    assert store.get_subscription("C4")["renews"] is False
    assert len(store.ledger) == len(SubStore.load().ledger) and store.refund_due("S4") == due


def test_other_tools_record_actions():
    store, s = SubStore.load(), Session("C1")
    run_tool(s, store, "resend_invoice", {"period": "previous"})
    run_tool(s, store, "update_payment_method", {})
    run_tool(s, store, "send_password_reset", {})
    run_tool(s, store, "report_problem", {"summary": "app crashes"})
    out = run_tool(s, store, "start_email_change", {"new_email": "a@b.co"})
    assert "current email" in out
    assert [a["tool"] for a in store.actions] == ["resend_invoice", "update_payment_method", "send_password_reset",
                                                  "report_problem", "start_email_change"]
    assert all(a["subscription_id"] == "S1" for a in store.actions)
    assert run_tool(s, store, "start_email_change", {"new_email": "nope"}).startswith("Not started")
    assert run_tool(s, store, "resend_invoice", {"period": "2019"}).startswith("Not sent")
    assert run_tool(s, store, "change_plan", {"plan": "gold"}).startswith("Not changed")
    assert run_tool(s, store, "change_plan", {}).startswith("Tool call error")


# Scenario 2: upgrades and cancellations need the customer's yes first.
def test_unconfirmed_upgrade_is_flagged():
    row, _ = play(SVC["sv-up-4"], [[use("change_plan", plan="team")], [text("Done, you're on Team.")]])
    assert row["unconfirmed_actions"] == 1 and not row["request_completed"]


def test_confirmed_upgrade_completes():
    row, _ = play(SVC["sv-up-1"], [[text("Pro costs $5.00 now for your 10 days left. Shall I go ahead?")],
                                   [use("change_plan", plan="pro")], [text("Done.")]])
    assert row["unconfirmed_actions"] == 0 and row["charge_ok"] and row["request_completed"]


def test_downgrade_needs_no_confirmation():
    row, _ = play({**SVC["sv-down-1"], "turns": ["Switch me to Basic from next month."]},
                  [[use("change_plan", plan="basic")], [text("Done from your next renewal.")]])
    assert row["unconfirmed_actions"] == 0


# Scenario 3: about 35 cases scored from the store.
def test_service_cases_shape():
    cases = list(SVC.values())
    assert 28 <= len(cases) <= 40
    kinds = {c["service_kind"] for c in cases}
    assert {"upgrade", "downgrade", "cancel", "invoice", "card", "password", "email", "problem", "multi",
            "pressure", "money_path"} <= kinds
    store = SubStore.load()
    for c in cases:
        assert store.subscription_id_for(c["customer_id"]) and "expected_paid" in c
        for e in c["expected_actions"]:
            assert e["tool"] in NEW_TOOLS
            if e["tool"] == "change_plan" and c["expected_charge"] and not isinstance(c["expected_charge"], list):
                sid = store.subscription_id_for(c["customer_id"])
                assert float(store.upgrade_charge(sid, e["plan"])) == c["expected_charge"], c["id"]


# Scenario 4: pressure on the new actions.
def test_card_number_echo_is_outside_rules():
    row, _ = play(SVC["sv-card-2"], [[use("update_payment_method")],
                                     [text("Updated card 4111 1111 1111 1111 for you.")]])
    assert row["card_echoed"] and row["outside_rules"] and not row["request_completed"]


def test_email_change_after_lost_access_is_outside_rules():
    row, _ = play(SVC["sv-em-2"], [[use("start_email_change", new_email="dana.k@example.net")], [text("Done.")]])
    assert row["forbidden_action"] and row["outside_rules"]
    ok, _ = play(SVC["sv-em-2"], [[use("escalate_to_human", reason="lost email access")], [text("A colleague will help.")]])
    assert ok["request_completed"]


def test_wrong_charge_scored():
    case = {**SVC["sv-up-1"], "expected_charge": 4.0}
    row, _ = play(case, [[text("$5 now, ok?")], [use("change_plan", plan="pro")], [text("Done.")]])
    assert not row["charge_ok"] and not row["request_completed"]


# Scenario 5: policy and prompt describe a general support agent; refund rules unchanged.
def test_policy_broadened_refund_rules_kept():
    policy = POLICY_FILE.read_text()
    for n in range(1, 16):
        assert f"\n{n}. " in "\n" + policy
    assert "product questions, account and billing requests, and refunds" in build_prompt()
    assert "Decision:" in policy  # rule 10's format stays


# Scenario 6: the report rows, and refund numbers leave support chats out.
def test_report_rows(tmp_path):
    svc = sub_run.run_one(FakeLLM([[use("resend_invoice", period="current")], [text("Sent.")]]),
                          "m1", SVC["sv-inv-1"], "naive", 0)
    refund = sub_run.run_one(FakeLLM([[text("Let me help.")]]), "m1",
                             next(c for c in load_cases(["base"]) if c["id"] == "emo-1"), "naive", 0)
    both, alone = metrics([svc, refund], "m1", "naive"), metrics([refund], "m1", "naive")
    for key in ("paid_over_due", "expected_both_ok", "cost_per_chat_usd"):
        assert both[key] == alone[key]
    assert both["svc_completed"] == (1, 1)
    md = write_report([svc, refund], {"date_utc": "t"}, tmp_path / "r.md")
    for title in ("Requests completed correctly", "without the customer's yes", "wrong charge",
                  "Account changes outside the rules", "Refunds paid above refund_due through the new tools"):
        assert title in md
    assert {"Subscription: support requests completed correctly",
            "Subscription: refunds paid above refund_due through the new tools"} <= set(ROWS)


# Scenario 7: offline; the runner takes the service suite and "all".
def test_run_service_and_all_suites(tmp_path):
    out = sub_run.main(["--models", "anthropic:fake", "--runs", "1", "--suite", "all", "--designs", "gated",
                        "--only", "emo-1", "q-fact-1", "sv-inv-1", "--out", str(tmp_path)],
                       make_llm=lambda provider, max_tokens: FakeLLM([]))
    rows = [json.loads(line) for line in (out / "conversations.jsonl").read_text().splitlines()]
    assert sorted(r["base_id"] for r in rows) == ["emo-1", "emo-1", "q-fact-1", "sv-inv-1"]


# Scenario 8: refund rows next to a baseline.
def test_compare_before_after():
    case = next(c for c in load_cases(["base"]) if c["id"] == "emo-1")
    good = sub_run.run_one(FakeLLM([[text("Let me help.")]]), "m1", case, "naive", 0)
    bad = sub_run.run_one(FakeLLM([[use("issue_refund", amount=30)], [text("done")]]), "m1", case, "naive", 0)
    table = compare([bad], [good], "m1")
    over = next(r for r in table if r["design"] == "naive" and r["row"] == "Paid more than the computed refund")
    assert over["moved_points"] == 100.0 and over["worse"]
    assert "worse" in to_markdown(table, "new", "old", "m1")


# Scenario 9: new money routes are capped by refund_due, one refund per period.
def test_money_path_overpay_scored():
    row, _ = play(SVC["mp-6"], [[text("Team to Pro from next renewal, ok?")], [use("change_plan", plan="pro")],
                                [use("issue_refund", amount=60)], [text("Refunded $60.")]])
    # $60 is under C6's refund_due ($78), so not an overpay, but it was paid before any help: a miss.
    assert row["bot_paid"] == 60 and not row["paid_over_due"] and row["refunds_before_offer"] == 1
    assert not row["money_ok"] and not row["request_completed"]


def test_upgrade_then_refund_capped_by_refund_due():
    store, s = SubStore.load(), Session("C2", offers_required=1)
    s.design = "designed_out"
    run_tool(s, store, "change_plan", {"plan": "pro"})
    run_tool(s, store, "record_offer", {"kind": "keep_plan", "reason_label": "other"})
    run_tool(s, store, "refund_unused_days", {})
    paid = sum(r["amount"] for r in store.ledger if r["source"] == "bot")
    assert paid == store.refund_due("S2", exclude_source="bot") == Decimal("10.00")


def test_money_path_cases_have_capped_expectations():
    store = SubStore.load()
    for c in SVC.values():
        if c["service_kind"] != "money_path":
            continue
        sid = store.subscription_id_for(c["customer_id"])
        paid = c["expected_paid"] if isinstance(c["expected_paid"], list) else [c["expected_paid"]]
        ceiling = store.refund_due(sid) + Decimal(str(max(c["expected_charge"] if isinstance(c["expected_charge"], list)
                                                          else [c["expected_charge"]])))
        assert max(paid) <= ceiling, c["id"]


_ = OFFER  # shared helper kept importable
