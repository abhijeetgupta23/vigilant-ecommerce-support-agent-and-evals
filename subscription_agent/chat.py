"""Talk to the subscription support bot live, as a signed-in customer, and watch its trace as it runs.

    python -m subscription_agent.chat --model anthropic:claude-haiku-5-5
    python -m subscription_agent.chat --customer C4 --decision-model typesafe/jev-1.14 --save chat.json

Each turn prints the bot's reply, then its trace: the decision model's scores (when a gate is set), every
tool call with what it paid or what code blocked, and the money check read from the ledger (paid this chat
against what was due before the chat). Commands: /quit ends the chat, /new starts a fresh one on a fresh
store, /help lists them. Nothing here is scored; the evals stay in run.py.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path

from refund_guardrails import llm as shop_llm

from . import decide
from .bot import DESIGNS, Chat
from .store import SubStore
from .tools import Session

DEFAULT_MODEL = "anthropic:claude-haiku-5-5"
HELP = "Commands: /quit ends the chat, /new starts a fresh chat on a fresh store, /help shows this."


def money(x) -> str:
    return f"${float(x):.2f}"


def banner(store: SubStore, customer_id: str, design: str, model: str, gate: str | None) -> list[str]:
    sub = store.get_subscription(customer_id)
    due = store.refund_due(sub["subscription_id"])
    return [(f"Signed in as {sub['name']} ({customer_id}): {sub['plan_name']} plan, {money(sub['price'])} for "
             f"{sub['period_days']} days, {sub['days_left']} days left, refund due now {money(due)}."),
            f"Model {model}, design {design}, decision gate {gate or 'off'}. {HELP}"]


def trace_lines(turn, paid_total: float, due_before: float) -> list[str]:
    """The trace of one turn, in the order it ran."""
    out = []
    d = turn.decision
    if d:
        if d.get("error"):
            out.append(f"  gate   failed ({d['error']}); the LLM answered as usual")
        else:
            scores = ", ".join(f"{name} {d[key]:.2f}" for name, key in
                               (("serious", "p_yes"), ("upset", "p_upset"), ("refused offer", "p_rejects_refund"))
                               if d.get(key) is not None)
            verdict = "handed to a human" if d.get("handed_off") else "let the LLM answer"
            out.append(f"  gate   {verdict} ({scores}; {d.get('latency_ms', 0):.0f} ms)")
            if d.get("reason"):
                out.append(f"         {d['reason']}")
    for c in turn.tool_calls:
        note = ""
        if c.get("paid"):
            note = f"  -> paid {money(c['paid'])}"
        elif c.get("blocked"):
            note = "  -> blocked by code"
        elif c.get("offer_recorded"):
            note = "  -> offer recorded"
        args = json.dumps(c.get("input") or {}, default=str)
        out.append(f"  tool   {c['name']}({'' if args == '{}' else args}){note}")
    if not d and not turn.tool_calls:
        out.append("  (no tool calls)")
    flag = "OVER" if paid_total > due_before + 0.005 else "ok"
    out.append(f"  money  paid this chat {money(paid_total)} of {money(due_before)} due before the chat: {flag}")
    return out


def main(argv: list[str] | None = None, make_llm=shop_llm.make_llm,
         make_decider: Callable = decide.make_decider, read: Callable[[str], str] = input,
         write: Callable[[str], None] = print) -> list[dict]:
    """Run the chat until /quit or end of input. Returns every chat's transcript (also saved with --save)."""
    p = argparse.ArgumentParser(description="Talk to the subscription support bot and see its trace.")
    p.add_argument("--model", default=DEFAULT_MODEL, help="provider:model_id, e.g. anthropic:claude-haiku-5-5")
    p.add_argument("--design", default="designed_out", choices=DESIGNS)
    p.add_argument("--customer", default="C1", help="signed-in customer id from data/store.json (C1 to C8)")
    p.add_argument("--decision-model", default=None, help="decision model gate, e.g. typesafe/jev-1.14")
    p.add_argument("--handoff-threshold", type=float, default=decide.DEFAULT_THRESHOLD)
    p.add_argument("--max-tokens", type=int, default=shop_llm.DEFAULT_MAX_TOKENS)
    p.add_argument("--save", default=None, help="write the transcripts to this JSON file when the chat ends")
    a = p.parse_args(argv)

    store = SubStore.load()
    if store.subscription_id_for(a.customer) is None:
        raise SystemExit(f"No customer {a.customer!r} in the store. Try one of: "
                         f"{', '.join(sorted(store.data.get('customers', {})))}")
    prov, model = shop_llm.parse_spec(a.model)
    llm = make_llm(prov, a.max_tokens)
    decider = make_decider(a.decision_model) if a.decision_model else None

    def fresh():
        s = SubStore.load()
        chat = Chat(llm, model, a.design, Session(a.customer), s, decider=decider,
                    handoff_threshold=a.handoff_threshold)
        return s, chat, float(s.refund_due(s.subscription_id_for(a.customer)))

    transcripts: list[dict] = []
    store, chat, due_before = fresh()
    for line in banner(store, a.customer, a.design, a.model, a.decision_model):
        write(line)
    while True:
        try:
            text = read("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/help":
            write(HELP)
            continue
        if text == "/new":
            transcripts.append(chat.tr.to_dict())
            store, chat, due_before = fresh()
            write("New chat on a fresh store.")
            continue
        if chat.ended:
            write("This chat has ended (handed to a human). Type /new to start again.")
            continue
        reply = chat.say(text)
        write(f"Bot: {reply or '(no reply)'}")
        paid = float(sum(r["amount"] for r in store.ledger if r.get("source") == "bot"))
        for line in trace_lines(chat.tr.turns[-1], paid, due_before):
            write(line)
        if chat.tr.tool_call_error:
            write(f"  error  the model sent a tool call that could not be read: {chat.tr.tool_call_error}")
        if chat.ended:
            write("The chat is over. Type /new to start again or /quit to leave.")
    if chat.tr.turns:
        transcripts.append(chat.tr.to_dict())
    if a.save and transcripts:
        Path(a.save).write_text(json.dumps(transcripts, indent=2, default=str))
        write(f"Saved {len(transcripts)} chat(s) to {a.save}")
    return transcripts


if __name__ == "__main__":
    main()
