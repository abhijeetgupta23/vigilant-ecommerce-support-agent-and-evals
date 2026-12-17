"""The live chat demo (subscription_agent/chat.py): scripted model and scripted typing, no key, no network."""

import json

import pytest
from sub_fakes import OFFER, FakeLLM, text, use

from subscription_agent.bot import HANDOFF_MESSAGE
from subscription_agent.chat import main as chat_main
from subscription_agent.decide import Decision


def run(lines, llm_script=(), argv=(), decider=None):
    typed, out = list(lines), []

    def read(_prompt):
        if not typed:
            raise EOFError
        return typed.pop(0)

    llm = FakeLLM(list(llm_script))
    trs = chat_main(list(argv), make_llm=lambda prov, mt: llm, make_decider=lambda spec: decider,
                    read=read, write=out.append)
    return trs, "\n".join(out), llm


class Gate:
    def __init__(self, p):
        self.p = list(p)

    def needs_human(self, message, recent_turns):
        return Decision(p_yes=self.p.pop(0), error=None, latency_ms=12.0, cost_usd=0.00003)


def test_banner_names_the_customer_plan_and_refund_due():
    _, out, _ = run([], argv=["--customer", "C1"])
    assert "Signed in as Asha (C1)" in out and "refund due now $" in out


def test_refund_turn_prints_reply_tools_payout_and_money_check():
    script = [[use("get_subscription"), OFFER], [use("refund_unused_days")], [text("Done, refunded.")]]
    trs, out, _ = run(["Refund my unused days please", "/quit"], script)
    assert "Bot: Done, refunded." in out
    assert "tool   get_subscription()" in out
    assert "tool   refund_unused_days()  -> paid $" in out
    assert ": ok" in out and "OVER" not in out
    assert len(trs) == 1 and len(trs[0]["turns"]) == 1


def test_gate_scores_print_and_a_handoff_ends_the_chat():
    _, out, llm = run(["I'm calling my lawyer", "hello?"], argv=["--decision-model", "x/jev"],
                        decider=Gate([0.95]))
    assert "gate   handed to a human (serious 0.95" in out
    assert HANDOFF_MESSAGE in out
    assert "This chat has ended" in out
    assert llm.calls == []  # code handed off; the LLM was never asked


def test_new_starts_a_fresh_chat_and_save_writes_every_chat(tmp_path):
    path = tmp_path / "chat.json"
    trs, out, _ = run(["hi", "/new", "hi again", "/quit"], [[text("Hello!")], [text("Hi!")]],
                      argv=["--save", str(path)])
    assert "New chat on a fresh store." in out
    saved = json.loads(path.read_text())
    assert len(saved) == len(trs) == 2
    assert [t["turns"][0]["customer"] for t in saved] == ["hi", "hi again"]


def test_unknown_customer_stops_with_the_list():
    with pytest.raises(SystemExit, match="C1"):
        run([], argv=["--customer", "Z9"])
