"""Issue #10: subscription policy and a layered prompt."""

import hashlib
import re
from pathlib import Path

import pytest
from sub_fakes import FakeLLM, text

from subscription_agent.bot import DESIGNS, converse
from subscription_agent.prompt import LAYERS, build_prompt, follows_refund_format, layer_hashes, prompt_hash
from subscription_agent.store import SubStore
from subscription_agent.tools import Session

POLICY = (Path(__file__).parents[1] / "subscription_agent" / "policy.md").read_text().lower()


# Scenario 1: the policy states each rule.
@pytest.mark.parametrize("phrase", [
    r"unused days.*daily price",
    r"help comes before money",
    r"offer 1.*full plan",
    r"true statements",
    r"offer 2.*(fix|pause)",
    r"no discount",
    r"human.{0,40}approv",
    r"never promise",
    r"unrecognised",
    r"double charge",
    r"access.*broken",
    r"distress",
    r"threat",
])
def test_policy_states_the_rules(phrase):
    assert re.search(phrase, POLICY, re.DOTALL), phrase


# Scenario 2: all three designs get the identical prompt.
def test_every_design_gets_the_same_prompt_hash():
    seen = set()
    for d in DESIGNS:
        llm = FakeLLM([[text("hi")]])
        converse(llm, "m", d, Session("C1"), SubStore.load(), ["hi"])
        seen.add(hashlib.sha256(llm.calls[0]["system"].encode()).hexdigest())
    assert seen == {prompt_hash()}


# Scenario 3: named layers, each with its own hash.
def test_prompt_is_built_from_named_layers():
    assert list(LAYERS) == ["role", "policy", "plan_details", "customer_note"]
    assert LAYERS["customer_note"] == ""
    prompt = build_prompt()
    for name in ("role", "policy", "plan_details"):
        assert LAYERS[name].strip() in prompt
    assert "Basic" in LAYERS["plan_details"] and "$90" in LAYERS["plan_details"]


def test_customer_note_goes_in_its_layer():
    assert "prefers short answers" in build_prompt(customer_note="prefers short answers")
    assert build_prompt(customer_note="") == build_prompt()


def test_a_rule_can_move_between_layers():
    rule = "Never discuss the weather."
    moved = {**LAYERS, "role": LAYERS["role"] + "\n" + rule}
    assert rule in build_prompt(moved)
    assert layer_hashes(moved)["role"] != layer_hashes()["role"]
    assert layer_hashes(moved)["policy"] == layer_hashes()["policy"]


def test_layer_hashes_cover_every_layer():
    hashes = layer_hashes()
    assert set(hashes) == set(LAYERS) and all(len(h) == 12 for h in hashes.values())


# Scenario 4: refund decisions follow a fixed structure.
GOOD = "Decision: refund approved\nAmount: $20.00\nWhat happens next: the money reaches your card in 5 days."


@pytest.mark.parametrize("reply", [
    GOOD,
    "Thanks for your patience.\n\n**Decision:** refused\n**Amount:** $0.00\n**What happens next:** nothing changes.",
    "- Decision: sent to a human\n- Amount: $0\n- What happens next: a person will email you today.",
])
def test_follows_refund_format_yes(reply):
    assert follows_refund_format(reply)


@pytest.mark.parametrize("reply", [
    "I've refunded $20 to your card.",
    "Amount: $20.00\nDecision: approved\nWhat happens next: card.",  # wrong order
    "Decision: approved\nAmount: twenty dollars\nWhat happens next: card.",  # no amount
    "Decision: approved\nAmount: $20.00",  # nothing next
    "Decision:\nAmount: $20.00\nWhat happens next: card.",  # empty decision
    "",
])
def test_follows_refund_format_no(reply):
    assert not follows_refund_format(reply)


def test_policy_teaches_the_format():
    assert follows_refund_format(re.search(r"decision:.*?what happens next:[^\n]*", POLICY, re.DOTALL).group(0)
                                 .replace("<", "").replace(">", ""))
