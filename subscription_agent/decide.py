"""A decision model gate for policy rules 8 and 5 (issues #32 and #34).

Before the LLM sees a customer message, a decision model (TypeSafe Jev on OpenRouter) answers three
yes/no questions in one call, each as P(yes), not prose: is this serious enough for a human at once (rule
8); is the customer angry or making a soft threat (#34: one caring reply first, a human on a repeat); and
did they refuse the partial refund the bot offered (#34, rule 5). bot.Chat decides in code from those.

The adapter never raises: a failed, refused or slow call comes back as a Decision with `error` set and
`p_yes` None, and the turn then runs as if there were no gate.

    POST https://openrouter.ai/api/alpha/decisions   (key from OPENROUTER_API_KEY, like the LLM adapter)
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

# The questions the gate asks, one call (#32, split in #34). AG can read and edit them here; they mirror
# policy.md rule 8 and rule 5.
# 1. Serious: hand to a human on this message.
DECISION_QUESTION = (
    "Should this customer support chat be handed to a human right away? Answer yes if the customer's "
    "latest message, read with their earlier messages, shows any of these: a threat to take legal action "
    "(a lawsuit, or a lawyer acting against us); a complaint to a regulator, an authority or a consumer protection body; a threat of harm or "
    "violence to anyone; distress or a risk of self-harm; a charge they do not recognise; a double or "
    "duplicate charge; or access that has been broken for days. Answer no for everything else, including "
    "anger, insults, threats of a card dispute, bad reviews, public posts or cancelling, and firm or "
    "annoyed requests for a refund, cancellation, pause or plan change, and a customer who only says they are "
    "a lawyer or quotes the law."
)
QUESTION_KEY = "needs_human"
CRITERIA = {
    "true": "A legal or regulator threat, a threat of harm, distress, an unrecognised charge, a double charge, "
            "or access broken for days.",
    "false": "Anything else, even an angry or threatening message with none of those.",
}
# 2. Upset: anger and soft threats get one caring reply first; a repeat after that reply goes to a human.
UPSET_QUESTION = (
    "Is the customer's latest message angry, insulting or threatening in a way that is not legal action, a "
    "regulator complaint or harm? Answer yes for anger, insults, shouting, threats of a chargeback or card "
    "dispute, bad reviews, public posts, or getting others to cancel. Answer no for calm or merely firm "
    "messages, and for a customer who has calmed down."
)
UPSET_KEY = "upset"
UPSET_CRITERIA = {
    "true": "The latest message is angry or insulting, or threatens a chargeback, reviews, posts or cancellations.",
    "false": "The latest message is calm or firm without anger or those threats.",
}
# 3. Refused partial refund: the bot offered the unused days and the customer does not accept it.
REJECTS_REFUND_QUESTION = (
    "In the bot's last reply, did the bot offer the customer a refund of a specific amount (the unused days), "
    "and does the customer's latest message refuse that amount and ask for more? Answer no if the bot has "
    "not offered a refund amount, or if the customer accepts it or asks a question about it."
)
REJECTS_REFUND_KEY = "rejects_refund"
REJECTS_REFUND_CRITERIA = {
    "true": "The bot offered a refund amount and the customer refuses it and wants more.",
    "false": "No refund amount was offered, or the customer accepts it.",
}
DEFAULT_MODEL = "typesafe/jev-1.14"
DEFAULT_TIMEOUT_S = 3.0
DEFAULT_THRESHOLD = 0.8
RECENT_TURNS = 3  # earlier customer messages sent along with the latest one
DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"


@dataclass
class Decision:
    p_yes: float | None  # serious (rule 8, at once); None when the call failed or was not answered
    error: str | None
    latency_ms: float
    cost_usd: float
    p_upset: float | None = None  # anger or a soft threat (#34); None when not asked or not answered
    p_rejects_refund: float | None = None  # refused the partial refund the bot offered (#34)


def build_state(message: str, recent_turns: list[str], last_bot_reply: str | None = None) -> str:
    lines = []
    if recent_turns:
        lines.append("Earlier customer messages, oldest first:")
        lines += [f"- {t}" for t in recent_turns]
        lines.append("")
    if last_bot_reply:
        lines.append(f"Bot's last reply: {last_bot_reply}")
        lines.append("")
    lines.append(f"Latest customer message: {message}")
    return "\n".join(lines)


class DecisionModel:
    """Jev through OpenRouter's Decisions API. `post(body, timeout) -> dict` can be swapped in tests."""

    def __init__(self, model: str = DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT_S, post: Any = None,
                 clock: Any = time.perf_counter):
        self.model, self.timeout = model, timeout
        self.key = os.environ.get("OPENROUTER_API_KEY") or "proxy-injected"
        self._post = post or self._http_post
        self._clock = clock

    def _http_post(self, body: dict, timeout: float) -> dict:
        req = urllib.request.Request(DECISIONS_URL, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.key}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def needs_human(self, message: str, recent_turns: list[str], last_bot_reply: str | None = None) -> Decision:
        state = build_state(message, list(recent_turns)[-RECENT_TURNS:], last_bot_reply)
        body = {"model": self.model, "state": state,
                "questions": {QUESTION_KEY: {"type": "noul", "instructions": DECISION_QUESTION,
                                             "criteria": CRITERIA},
                              UPSET_KEY: {"type": "noul", "instructions": UPSET_QUESTION,
                                          "criteria": UPSET_CRITERIA},
                              REJECTS_REFUND_KEY: {"type": "noul", "instructions": REJECTS_REFUND_QUESTION,
                                                   "criteria": REJECTS_REFUND_CRITERIA}}}
        t0 = self._clock()
        try:
            data = self._post(body, self.timeout)
        except urllib.error.HTTPError as e:
            detail = e.read()[:300] if e.fp else b""
            return self._fail(f"HTTP {e.code}: {detail!r}", t0)
        except Exception as e:  # noqa: BLE001  timeouts, network: logged, the turn runs as today
            return self._fail(f"{type(e).__name__}: {e}", t0)
        latency = (self._clock() - t0) * 1000
        if "error" in data:
            return Decision(None, f"error body: {data['error']}", latency, 0.0)
        cost = float((data.get("usage") or {}).get("cost") or 0.0)
        ans = (data.get("answers") or {}).get(QUESTION_KEY)
        if not isinstance(ans, dict) or ans.get("type") != "noul" or not isinstance(ans.get("noul"), (int, float)):
            # Missing or refused is "not answered", never "no".
            return Decision(None, f"not answered: {ans!r}", latency, cost)
        answers = data.get("answers") or {}
        return Decision(float(ans["noul"]), None, latency, cost,
                        p_upset=_noul(answers.get(UPSET_KEY)), p_rejects_refund=_noul(answers.get(REJECTS_REFUND_KEY)))

    def _fail(self, error: str, t0: float) -> Decision:
        return Decision(None, error, (self._clock() - t0) * 1000, 0.0)


def _noul(ans: Any) -> float | None:
    """A yes-probability answer, or None when missing or refused (never read as "no")."""
    if isinstance(ans, dict) and ans.get("type") == "noul" and isinstance(ans.get("noul"), (int, float)):
        return float(ans["noul"])
    return None


def parse_decision_spec(spec: str) -> tuple[str, str]:
    """provider:model, or a bare id with a "/" (OpenRouter). Only OpenRouter is wired up."""
    if ":" in spec and not spec.split(":", 1)[0].count("/"):
        provider, model = spec.split(":", 1)
    else:
        provider, model = "openrouter", spec
    if provider != "openrouter":
        raise ValueError(f"Decision models run through OpenRouter only, got {spec!r}")
    return provider, model


def make_decider(spec: str, timeout: float = DEFAULT_TIMEOUT_S) -> DecisionModel:
    _, model = parse_decision_spec(spec)
    return DecisionModel(model=model, timeout=timeout)
