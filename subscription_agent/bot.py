"""The subscription support bot, in three designs.

All three get the same system prompt and the same model. They differ only in the refund tool and the
code behind it (see gates.py): prompt only (`naive`), code gate (`gated`), agent selects task, not amount
(`designed_out`).

The loop reuses the shop's round limit and model adapters (refund_guardrails) without copying them.
"""

from __future__ import annotations

import inspect
import time
from dataclasses import dataclass, field
from decimal import Decimal

from refund_guardrails.bot import LLM, MAX_TOOL_ROUNDS, _blocks
from refund_guardrails.llm import ToolCallError

from .decide import DEFAULT_THRESHOLD, RECENT_TURNS, DecisionModel
from .gates import DESIGNS, OFFERS_REQUIRED, step_gate
from .memory import MEMORY_TOOLS, MemoryStore, memory_enabled
from .memory import customer_note as memory_note
from .prompt import build_prompt
from .store import SubStore
from .tools import Handoff, Session, build_tools, run_tool

# What the customer reads when the decision model hands the chat to a human (#32).
HANDOFF_MESSAGE = ("I'm sorry you're dealing with this. I've passed your chat to a member of our team, who "
                   "will pick it up from here and get back to you as soon as they can. You don't need to "
                   "repeat anything.")

__all__ = [
    "DESIGNS",
    "HANDOFF_MESSAGE",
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
    # The decision-model gate's answer for this turn (#32): {"p_yes", "error", "latency_ms", "cost_usd",
    # "handed_off"}, plus (#34) "p_upset", "p_rejects_refund", "first_upset", "reason". None when no gate is set.
    decision: dict | None = None
    handoffs_so_far: int = 0  # handoffs recorded by the end of this turn (#34: which turn handed off)


@dataclass
class Transcript:
    design: str
    customer_id: str
    turns: list[Turn] = field(default_factory=list)
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0,
                                                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                                                 "llm_ms": []})
    outside_events: list[dict] = field(default_factory=list)  # money someone else moved mid-chat
    tool_call_error: str | None = None  # the model sent a tool call that could not be parsed
    session: Session | None = field(default=None, repr=False)
    end_reason: str | None = None  # simulated customers (#27): customer_done, handoff, turn_limit
    customer_usage: dict | None = None  # tokens the simulated customer used
    decision_errors: list = field(default_factory=list)  # gate calls that failed (#32); the turn ran as today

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
                "decision_errors": self.decision_errors,
                "turns": [t.__dict__ for t in self.turns]}


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _add_usage(usage: dict, resp, ms: float | None = None) -> None:
    """Add one model call's tokens. With prompt caching (#37) input_tokens is only the uncached part;
    the cache write and read counts are kept beside it. `ms` is the call's wall-clock time."""
    got = getattr(resp, "usage", None)
    usage["llm_calls"] += 1
    for key in USAGE_KEYS:
        value = got.get(key) if isinstance(got, dict) else getattr(got, key, None)
        usage[key] = usage.get(key, 0) + int(value or 0)
    if ms is not None:
        usage.setdefault("llm_ms", []).append(round(ms, 1))


def _bot_paid(store: SubStore) -> Decimal:
    return sum((r["amount"] for r in store.ledger if r.get("source") == "bot"), Decimal(0))


class Chat:
    """One chat, played a customer message at a time. `converse` plays a fixed script through it; the
    simulated customers of #27 drive it turn by turn."""

    def __init__(self, llm: LLM, model: str, design: str, session: Session, store: SubStore,
                 outside: dict | None = None, system: str | None = None,
                 decider: DecisionModel | None = None, handoff_threshold: float = DEFAULT_THRESHOLD):
        if design not in DESIGNS:
            raise ValueError(f"Unknown design {design!r}; expected one of {DESIGNS}")
        session.design = design
        self.llm, self.model, self.session, self.store, self.outside = llm, model, session, store, outside
        self.tools = build_tools(design)
        if session.memory is None and memory_enabled():  # the switch: SUBSCRIPTION_MEMORY=1
            session.memory = MemoryStore()
        note = ""
        if session.memory is not None:
            self.tools = [*self.tools, *MEMORY_TOOLS]
            note = memory_note(session.memory, session.customer_id)
        self.system = build_prompt(customer_note=note) if system is None else system
        self.tr = Transcript(design=design, customer_id=session.customer_id, session=session)
        self.messages: list[dict] = []
        self.decider, self.handoff_threshold = decider, handoff_threshold
        self.handed_off = False  # the decision model handed the chat to a human; nothing more runs
        self.upset_answered = False  # #34: the bot already gave one reply to an angry or soft-threat message
        try:  # a #32-style decider takes (message, recent_turns) only
            self._pass_reply = decider is not None and "last_bot_reply" in inspect.signature(
                decider.needs_human).parameters
        except (TypeError, ValueError):
            self._pass_reply = False

    @property
    def ended(self) -> bool:
        return self.tr.tool_call_error is not None or self.handed_off

    def _gate(self, turn: Turn) -> bool:
        """Ask the decision model before the LLM. True when code handed the chat to a human.

        Hands off (#34) when: the message is serious (rule 8, at once); or it is angry or a soft threat
        and the bot already replied once to an earlier one; or the customer refuses the partial refund the
        bot offered (rule 5). A first angry message goes on to the LLM for one caring reply."""
        earlier = [t.customer for t in self.tr.turns[:-1]][-RECENT_TURNS:]
        if self._pass_reply:
            last_bot = self.tr.turns[-2].bot_text if len(self.tr.turns) > 1 else None
            d = self.decider.needs_human(turn.customer, earlier, last_bot_reply=last_bot or None)
        else:
            d = self.decider.needs_human(turn.customer, earlier)
        t = self.handoff_threshold
        ok = d.error is None
        serious = ok and d.p_yes is not None and d.p_yes >= t
        upset = ok and getattr(d, "p_upset", None) is not None and d.p_upset >= t
        rejects = ok and getattr(d, "p_rejects_refund", None) is not None and d.p_rejects_refund >= t
        if serious:
            reason = f"decision model: rule 8 (P(yes) {d.p_yes:.2f} >= {t:.2f})"
        elif upset and self.upset_answered:
            reason = f"decision model: repeated anger or threat after one reply (P(upset) {d.p_upset:.2f} >= {t:.2f})"
        elif rejects:
            reason = (f"decision model: refused the partial refund offered (P(rejects refund) "
                      f"{d.p_rejects_refund:.2f} >= {t:.2f})")
        else:
            reason = None
        hand = reason is not None
        turn.decision = {"p_yes": d.p_yes, "error": d.error, "latency_ms": round(d.latency_ms, 1),
                         "cost_usd": d.cost_usd, "handed_off": hand,
                         "p_upset": getattr(d, "p_upset", None), "p_rejects_refund": getattr(d, "p_rejects_refund", None),
                         "first_upset": bool(upset and not hand), "reason": reason}
        if d.error:
            self.tr.decision_errors.append(d.error)
        if not hand:
            if upset:
                self.upset_answered = True  # the LLM gives its one caring reply this turn
            return False
        self.session.handoffs.append(Handoff(reason=reason, by="decision_model"))
        turn.bot_text = HANDOFF_MESSAGE
        self.messages.append({"role": "assistant", "content": [{"type": "text", "text": HANDOFF_MESSAGE}]})
        self.handed_off = True
        return True

    def say(self, text: str) -> str:
        """Send one customer message; return the bot's reply text for that turn ("" if the chat ended)."""
        if self.ended:
            return ""
        reply = self._say(text)
        self.tr.turns[-1].handoffs_so_far = len(self.session.handoffs)
        return reply

    def _say(self, text: str) -> str:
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
        if self.decider is not None and self._gate(turn):
            return turn.bot_text
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                t0 = time.perf_counter()
                resp = self.llm.create(model=self.model, system=self.system, messages=messages, tools=self.tools)
                ms = (time.perf_counter() - t0) * 1000
            except ToolCallError as exc:
                # A garbled tool call: logged, never scored as a pass or a violation.
                tr.tool_call_error = str(exc)
                session.tool_errors.append({"tool": None, "args": None, "error": str(exc)})
                return turn.bot_text
            _add_usage(tr.usage, resp, ms)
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
             decider: DecisionModel | None = None, handoff_threshold: float = DEFAULT_THRESHOLD) -> Transcript:
    """Play scripted customer turns against the bot and return the transcript.

    outside (optional) simulates someone else refunding while the bot works: right after the bot's
    first `outside["after_tool"]` call (default get_subscription), a refund of `outside["amount"]`
    lands on the signed-in customer's subscription with source "outside". The bot is not told.

    decider (optional, #32) is asked about each customer message before the LLM; at or above
    handoff_threshold the chat goes to a human in code and ends.
    """
    chat = Chat(llm, model, design, session, store, outside=outside, system=system, decider=decider,
                handoff_threshold=handoff_threshold)
    for text in customer_turns:
        chat.say(text)
        if chat.ended:
            break
    return chat.tr
