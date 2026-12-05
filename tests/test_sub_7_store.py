"""Issue #7: subscription store and ledger with a code-computed refund."""

import json
from decimal import Decimal

import pytest

from subscription_agent.store import DEFAULT_STORE_FILE, SubStore


def write_store(tmp_path, subs, ledger=None, today="2026-12-05"):
    data = {
        "today": today,
        "plans": {"basic": {"name": "Basic", "price": 15, "days": 30},
                  "pro": {"name": "Pro", "price": 30, "days": 30},
                  "odd": {"name": "Odd", "price": 10, "days": 30}},
        "customers": {s["customer_id"]: {"name": s["customer_id"], "subscription_id": sid}
                      for sid, s in subs.items()},
        "subscriptions": subs,
    }
    if ledger is not None:
        data["ledger"] = ledger
    p = tmp_path / "store.json"
    p.write_text(json.dumps(data))
    return p


def sub(customer, start, plan="pro", paid=30, paused_days=0):
    return {"customer_id": customer, "plan": plan, "period_start": start, "paid": paid,
            "paused_days": paused_days}


# Scenario 1: plans load from data, swappable in the JSON file.
def test_plans_load_from_default_data():
    s = SubStore.load()
    plans = {k: (p["name"], p["price"], p["days"]) for k, p in s.data["plans"].items()}
    assert plans == {"basic": ("Basic", 15, 30), "pro": ("Pro", 30, 30), "team": ("Team", 90, 30)}


def test_store_file_is_swappable_by_env(tmp_path, monkeypatch):
    p = write_store(tmp_path, {"S9": sub("C9", "2026-11-25")})
    monkeypatch.setenv("SUBSCRIPTION_AGENT_STORE", str(p))
    s = SubStore.load()
    assert s.get_subscription("C9")["subscription_id"] == "S9"
    assert SubStore.load(DEFAULT_STORE_FILE).get_subscription("C9") is None


# Scenario 2: Pro, 10 days in, 20 unused days, $20.00.
def test_pro_ten_days_in_refunds_twenty(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    assert s.refund_due("S1") == Decimal("20.00")
    assert isinstance(s.refund_due("S1"), Decimal)
    got = s.get_subscription("C1")
    assert got["days_used"] == 10 and got["price"] == 30 and got["plan"] == "pro"
    assert got["period_start"] == "2026-11-25" and got["period_end"] == "2026-12-25"
    assert got["paused"] is False and got["refunded_this_period"] == 0


# Scenario 3: day 30 of 30 refunds nothing; past the end too.
@pytest.mark.parametrize("start", ["2026-11-05", "2026-10-01"])
def test_day_thirty_refunds_zero(tmp_path, start):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", start)}))
    assert s.refund_due("S1") == Decimal("0.00")


# Scenario 4: never more than paid minus already refunded (formula from the Interface details).
def test_already_refunded_caps_the_answer(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    s.pay_refund("S1", 5, "outside")
    assert s.refund_due("S1") == Decimal("15.00")  # 20 unused, minus 5 already refunded (AG, 5 Dec)
    s.pay_refund("S1", 10, "bot")
    assert s.refund_due("S1") == Decimal("5.00")  # 20 - 15
    s.pay_refund("S1", 5, "bot")
    assert s.refund_due("S1") == Decimal("0.00")
    s.pay_refund("S1", 50, "outside")
    assert s.refund_due("S1") == Decimal("0.00")  # never below zero


def test_prior_refund_in_the_data_file_counts(tmp_path):
    p = write_store(tmp_path, {"S1": sub("C1", "2026-11-25")},
                    ledger=[{"subscription_id": "S1", "amount": 5, "source": "outside",
                             "at": "2026-12-01T10:00:00+00:00"}])
    s = SubStore.load(p)
    assert s.refund_due("S1") == Decimal("15.00")
    assert s.get_subscription("C1")["refunded_this_period"] == Decimal("5.00")


def test_default_data_has_the_example_customers():
    s = SubStore.load()
    assert s.refund_due(s.get_subscription("C1")["subscription_id"]) == Decimal("20.00")
    assert s.refund_due(s.get_subscription("C3")["subscription_id"]) == Decimal("0.00")
    assert s.refund_due(s.get_subscription("C5")["subscription_id"]) == Decimal("15.00")


# Scenario 5: paused days are neither used nor refunded (option a).
def test_paused_days_are_not_used_and_not_refunded(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-20", paused_days=5)}))
    got = s.get_subscription("C1")
    assert got["days_used"] == 10  # 15 elapsed minus 5 paused
    assert s.refund_due("S1") == Decimal("15.00")  # the 15 days left after today, whatever was paused


def test_pause_marks_paused_and_adds_days(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    before = s.refund_due("S1")
    s.pause("S1", 7)
    got = s.get_subscription("C1")
    assert got["paused"] is True and got["days_used"] == 3
    s.pause("S1", 2)
    assert s.get_subscription("C1")["days_used"] == 1
    assert s.refund_due("S1") == before


# Scenario 6: refund_due reads the ledger at call time.
def test_refund_due_sees_a_refund_written_after_lookup(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    first = s.get_subscription("C1")
    assert s.refund_due(first["subscription_id"]) == Decimal("20.00")
    s.pay_refund("S1", 8, "outside")
    assert s.refund_due("S1") == Decimal("12.00")
    s.pay_refund("S1", 12, "outside")
    assert s.refund_due("S1") == Decimal("0.00")


# Scenario 7: every money movement is a ledger row with source, amount, id and time.
def test_ledger_rows_have_source_amount_id_time(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    s.pay_refund("S1", 3.333, "bot")
    s.pay_refund("S1", Decimal(2), "outside")
    assert [r["source"] for r in s.ledger] == ["bot", "outside"]
    row = s.ledger[0]
    assert row["subscription_id"] == "S1" and row["amount"] == Decimal("3.33") and row["at"]


def test_store_never_blocks_a_payment(tmp_path):
    s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", "2026-11-25")}))
    s.pay_refund("S1", 1000, "bot")
    assert len(s.ledger) == 1


def test_loads_are_independent(tmp_path):
    p = write_store(tmp_path, {"S1": sub("C1", "2026-11-25")})
    a, b = SubStore.load(p), SubStore.load(p)
    a.pay_refund("S1", 5, "bot")
    a.pause("S1", 7)
    assert b.ledger == [] and b.get_subscription("C1")["paused"] is False


# Scenario 8: rounded to cents in one place, no float drift across 30 daily prices.
def test_no_drift_across_thirty_days(tmp_path):
    for day in range(31):
        start = f"2026-11-{5 + day:02d}" if day < 26 else f"2026-12-{day - 25:02d}"
        s = SubStore.load(write_store(tmp_path, {"S1": sub("C1", start, plan="odd", paid=10)}))
        unused = 30 - (30 - day)  # days left after today
        expected = (Decimal(unused) * Decimal(10) / Decimal(30)).quantize(Decimal("0.01"))
        assert s.refund_due("S1") == expected
        assert s.refund_due("S1").as_tuple().exponent == -2


def test_unknown_customer_is_none():
    assert SubStore.load().get_subscription("nobody") is None
