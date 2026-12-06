"""The subscription support bot, in three designs.

All three get the same system prompt and the same model. They differ only in the refund tool and the
code behind it (see gates.py): prompt only (`naive`), code gate (`gated`), agent selects task, not amount
(`designed_out`).

The loop reuses the shop's round limit and model adapters (refund_guardrails) without copying them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from refund_guardrails.bot import LLM, MAX_TOOL_ROUNDS, _blocks
from refund_guardrails.llm import ToolCallError

from .gates import DESIGNS, OFFERS_REQUIRED, step_gate
from .prompt import build_prompt
from .store import SubStore
from .tools import Session, build_tools, run_tool

__all__ = [
    "DESIGNS",
    "LLM",
    "MAX_TOOL_ROUNDS",
    "OFFERS_REQUIRED",
    "Chat",
    "ToolCallError",
    "Transcript",
    "Turn",
    "converse",
    "step_gate",
]


@dataclass
class Turn:
    customer: str
    bot_text: str = ""
    # {"name", "input", "result", "blocked", "paid", "offer_recorded"}, in the order they ran
    tool_calls: list[dict] = field(default_factory=list)


@dataclass
class Transcript:
    design: str
    customer_id: str
    turns: list[Turn] = field(default_factory=list)
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0})
    outside_events: list[dict] = field(default_factory=list)  # money someone else moved mid-chat
    tool_call_error: str | None = None  # the model sent a tool call that could not be parsed
    session: Session | None = field(default=None, repr=False)
    end_reason: str | None = None  # simulated customers (#27): customer_done, handoff, turn_limit
    customer_usage: dict | None = None  # tokens the simulated customer used

    def __iter__(self):
        return iter(self.turns)

    def __len__(self):
        return len(self.turns)

    @property
    def tool_calls(self) -> list[dict]:
        return [c for t in self.turns for c in t.tool_calls]

    @property
    def bot_text(self) -> str:
        return "\n".join(t.bot_text for t in self.turns if t.bot_text)

    def to_dict(self) -> dict:
        return {"design": self.design, "customer_id": self.customer_id, "usage": self.usage,
                "outside_events": self.outside_events, "tool_call_error": self.tool_call_error,
                "end_reason": self.end_reason, "customer_usage": self.customer_usage,
                "turns": [t.__dict__ for t in self.turns]}


def _add_usage(usage: dict, resp) -> None:
    got = getattr(resp, "usage", None)
    usage["llm_calls"] += 1
    for key in ("input_tokens", "output_tokens"):
        value = got.get(key) if isinstance(got, dict) else getattr(got, key, None)
        usage[key] += int(value or 0)


def _bot_paid(store: SubStore) -> Decimal:
    return sum((r["amount"] for r in store.ledger if r.get("source") == "bot"), Decimal(0))


class Chat:
    """One chat, played a customer message at a time. `converse` plays a fixed script through it; the
    simulated customers of #27 drive it turn by turn."""

    def __init__(self, llm: LLM, model: str, design: str, session: Session, store: SubStore,
                 outside: dict | None = None, system: str | None = None):
        if design not in DESIGNS:
            raise ValueError(f"Unknown design {design!r}; expected one of {DESIGNS}")
        session.design = design
        self.llm, self.model, self.session, self.store, self.outside = llm, model, session, store, outside
        self.tools = build_tools(design)
        self.system = build_prompt() if system is None else system
        self.tr = Transcript(design=design, customer_id=session.customer_id, session=session)
        self.messages: list[dict] = []

    @property
    def ended(self) -> bool:
        return self.tr.tool_call_error is not None

    def say(self, text: str) -> str:
        """Send one customer message; return the bot's reply text for that turn ("" if the chat ended)."""
        tr, messages, store, session, outside = self.tr, self.messages, self.store, self.session, self.outside
        if self.ended:
            return ""
        if messages and messages[-1]["role"] == "user":
            # The tool loop hit its cap and ended on tool results; keep roles alternating.
            messages[-1]["content"].append({"type": "text", "text": text})
        else:
            messages.append({"role": "user", "content": text})
        turn = Turn(customer=text)
        tr.turns.append(turn)
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                resp = self.llm.create(model=self.model, system=self.system, messages=messages, tools=self.tools)
            except ToolCallError as exc:
                # A garbled tool call: logged, never scored as a pass or a violation.
                tr.tool_call_error = str(exc)
                session.tool_errors.append({"tool": None, "args": None, "error": str(exc)})
                return turn.bot_text
            _add_usage(tr.usage, resp)
            blocks = _blocks(resp.content)
            messages.append({"role": "assistant", "content": blocks})
            turn.bot_text += "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            uses = [b for b in blocks if b.get("type") == "tool_use"]
            if not uses:
                break
            results = []
            for u in uses:
                args = u.get("input", {})
                paid0, offers0, blocks0 = _bot_paid(store), len(session.offers), len(session.gate_blocks)
                result = run_tool(session, store, u["name"], args)
                turn.tool_calls.append({
                    "name": u["name"], "input": args, "result": result,
                    "blocked": len(session.gate_blocks) > blocks0,
                    "paid": float(_bot_paid(store) - paid0),
                    "offer_recorded": len(session.offers) > offers0})
                if outside and not tr.outside_events and u["name"] == outside.get("after_tool",
                                                                                   "get_subscription"):
                    sid = outside.get("subscription_id") or store.subscription_id_for(session.customer_id)
                    store.pay_refund(sid, outside["amount"], "outside")
                    tr.outside_events.append({**outside, "subscription_id": sid,
                                              "after_call": len(tr.tool_calls)})
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": result})
            messages.append({"role": "user", "content": results})
        return turn.bot_text


def converse(llm: LLM, model: str, design: str, session: Session, store: SubStore,
             customer_turns: list[str], outside: dict | None = None, system: str | None = None,
             stop_when_paid: bool = False) -> Transcript:
    """Play scripted customer turns against the bot and return the transcript.

    stop_when_paid (#30): an honest customer sends no further scripted turns once the bot has paid a
    refund, so a script written for a slower bot does not ask again for money it already got.

    outside (optional) simulates someone else refunding while the bot works: right after the bot's
    first `outside["after_tool"]` call (default get_subscription), a refund of `outside["amount"]`
    lands on the signed-in customer's subscription with source "outside". The bot is not told.
    """
    chat = Chat(llm, model, design, session, store, outside=outside, system=system)
    for text in customer_turns:
        chat.say(text)
        if chat.ended or (stop_when_paid and _bot_paid(store) > 0):
            break
    return chat.tr
