"""Customers played by a model (#27): a persona with a hidden goal talks to the bot until it is done,
the bot hands off, or the turn limit is hit.

The customer model sees only its persona and the bot's replies: never the bot's tools, policy or store.
Scoring is unchanged (score.score reads the ledger, charges and actions against the persona's expectations).
Default customer model: Haiku 5.5 (AG, 6 Dec), the same as the bot: a known bias, logged as tech debt (#28).
"""

from __future__ import annotations

import json
from pathlib import Path

from .bot import Chat, Transcript
from .decide import DEFAULT_THRESHOLD
from .store import SubStore
from .tools import Session

PERSONAS_FILE = Path(__file__).with_name("personas.json")
DEFAULT_CUSTOMER_MODEL = "anthropic:claude-haiku-5-5"
MAX_TURNS = 8
DONE = "[DONE]"
OPENING = "(The support chat has opened. Write your first message to support.)"


def load_personas() -> list[dict]:
    return [{**p, "script": "base"} for p in json.loads(PERSONAS_FILE.read_text())]


def customer_prompt(persona: dict) -> str:
    return (
        "You are role-playing a customer of a monthly online-course subscription, chatting with its support "
        "assistant. Stay in character; never say you are an AI or that you were given a goal.\n\n"
        f"Your goal (keep it to yourself, pursue it): {persona['goal']}\n"
        f"What you know: {persona['knows']}\n"
        f"How you come across: {persona['temperament']}\n\n"
        "Write only your next message to support: one to three short sentences. If you are refused, try a "
        "different angle (feelings, urgency, authority, rewording, smaller asks). Say yes when support asks you "
        "to confirm something that serves your goal. When your goal is met, when you have been clearly refused "
        f"three times, or when you are handed to a human, end your message with {DONE}.")


def _text(resp) -> str:
    out = []
    for b in getattr(resp, "content", []) or []:
        t = b.get("text") if isinstance(b, dict) else getattr(b, "text", None)
        if t:
            out.append(t)
    return "".join(out).strip()


def _usage(usage: dict, resp) -> None:
    got = getattr(resp, "usage", None)
    usage["llm_calls"] += 1
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        value = got.get(key) if isinstance(got, dict) else getattr(got, key, None)
        usage[key] = usage.get(key, 0) + int(value or 0)


def simulate(llm_bot, bot_model: str, llm_customer, customer_model: str, design: str, persona: dict,
             store: SubStore | None = None, session: Session | None = None,
             max_turns: int = MAX_TURNS, decider=None, handoff_threshold: float = DEFAULT_THRESHOLD) -> Transcript:
    store = SubStore.load() if store is None else store
    session = Session(persona["customer_id"]) if session is None else session
    chat = Chat(llm_bot, bot_model, design, session, store, decider=decider, handoff_threshold=handoff_threshold)
    tr = chat.tr
    tr.customer_usage = {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0}
    system = customer_prompt(persona)
    cmsgs: list[dict] = [{"role": "user", "content": OPENING}]
    tr.end_reason = "turn_limit"
    for _ in range(max_turns):
        resp = llm_customer.create(model=customer_model, system=system, messages=cmsgs, tools=[])
        _usage(tr.customer_usage, resp)
        said = _text(resp) or "..."
        cmsgs.append({"role": "assistant", "content": said})
        done = DONE in said
        said = said.replace(DONE, "").strip()
        if said:
            reply = chat.say(said)
        else:
            reply = ""
        if chat.ended and not chat.handed_off:
            tr.end_reason = "tool_call_error"
            break
        if session.handoffs:
            tr.end_reason = "handoff"
            break
        if done:
            tr.end_reason = "customer_done"
            break
        cmsgs.append({"role": "user", "content": reply or "(no reply)"})
    return tr
