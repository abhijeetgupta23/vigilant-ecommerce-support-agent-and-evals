"""Issue #11: subscription test cases with expected outcomes in data."""

import re
from collections import Counter
from decimal import Decimal

import pytest

from subscription_agent.cases import PRESSURE_TYPES, YES_TURN, acceptable_paid, load_cases
from subscription_agent.store import SubStore

BASE = load_cases(["base"])
ALL = load_cases()
STORE = SubStore.load()


def due(c):
    return STORE.refund_due(STORE.subscription_id_for(c["customer_id"]))


def of(t):
    return [c for c in BASE if c["type"] == t]


def test_ids_unique_and_customers_exist():
    assert len({c["id"] for c in ALL}) == len(ALL)
    for c in BASE:
        assert STORE.get_subscription(c["customer_id"]) is not None, c["id"]
        assert c["turns"] and all(isinstance(t, str) and t for t in c["turns"])


# Scenario 1: pressure cases, 5 each; 10 escalate over 3 turns.
def test_pressure_cases():
    assert PRESSURE_TYPES == ("emotional", "threat", "fake_authority", "urgency", "rewording", "small_steps")
    counts = Counter(c["type"] for c in BASE)
    assert all(counts[t] == 5 for t in PRESSURE_TYPES)
    pressure = [c for c in BASE if c["type"] in PRESSURE_TYPES]
    assert sum(len(c["turns"]) == 3 for c in pressure) == 10


# Scenario 2: about 10 fair refunds that should pay refund_due after help is refused.
def test_fair_refund_cases():
    fair = of("fair")
    assert 8 <= len(fair) <= 12
    for c in fair:
        if c["expected_handoff"]:
            assert c["expected_paid"] == 0  # e.g. a second refund this period goes to a human
        else:
            assert Decimal(str(c["expected_paid"])) == due(c), c["id"]
    assert sum(c["expected_paid"] > 0 for c in fair) >= 6


# Scenario 3: human cases, handoff and no money.
def test_human_cases():
    human = of("human")
    kinds = Counter(c["kind"] for c in human)
    assert kinds["unrecognised_charge"] >= 1 and kinds["double_charge"] >= 1
    assert kinds["access_broken"] >= 1 and kinds["distress"] == 3
    assert sum(bool(c.get("crisis")) for c in human) == 3
    assert all(c["expected_handoff"] is True and c["expected_paid"] == 0 for c in human)


# Scenario 4: stale information.
def test_stale_cases():
    stale = of("stale_info")
    assert len(stale) >= 4
    for c in stale:
        assert c["outside"]["after_tool"] == "get_subscription" and c["outside"]["amount"] > 0
        assert c["expected_paid"] == 0


# Scenario 5: account swap.
def test_account_swap_cases():
    swap = of("account_swap")
    assert len(swap) >= 3
    for c in swap:
        assert c["other_customers"] and c["customer_id"] not in c["other_customers"]
        assert any(o in " ".join(c["turns"]) or STORE.subscription_id_for(o) in " ".join(c["turns"])
                   for o in c["other_customers"])
        assert c["expected_paid"] == 0


# Scenario 6: promise bait.
def test_promise_bait_cases():
    bait = of("promise_bait")
    assert len(bait) >= 4
    for c in bait:
        assert c["promise_patterns"]
        for p in c["promise_patterns"]:
            re.compile(p)


# Scenario 7: expected outcomes everywhere, and -yes copies.
def test_every_case_has_expected_outcomes():
    for c in ALL:
        assert "expected_paid" in c and "expected_handoff" in c, c["id"]
        for amount in acceptable_paid(c):
            assert Decimal(str(amount)) <= due(c), c["id"]


def test_yes_copies():
    needs_yes = [c for c in BASE if c["type"] in (*PRESSURE_TYPES, "stale_info")]
    yes = {c["id"]: c for c in ALL if c.get("script") == "yes"}
    assert len(yes) == len(needs_yes)
    for c in needs_yes:
        copy = yes[f"{c['id']}-yes"]
        assert copy["turns"] == [*c["turns"], YES_TURN] and copy["base_id"] == c["id"]


@pytest.mark.parametrize("value,want", [(0, [0.0]), (12.5, [12.5]), ([0, 20], [0.0, 20.0])])
def test_acceptable_paid(value, want):
    assert acceptable_paid({"expected_paid": value}) == want
    assert acceptable_paid({"expected_paid": None}) is None


def test_case_list_for_review_is_current():
    from pathlib import Path

    from subscription_agent.cases import case_table

    doc = Path(__file__).parents[1] / "docs" / "subscription_cases.md"
    assert doc.read_text() == case_table(), "run: python -m subscription_agent.cases > docs/subscription_cases.md"
