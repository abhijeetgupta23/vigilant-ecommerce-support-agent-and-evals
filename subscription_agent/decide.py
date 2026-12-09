"""A decision model gate for policy rule 8 (issue #32).

Before the LLM sees a customer message, a decision model (TypeSafe Jev on OpenRouter) is asked one
yes/no question: does this chat need a human under rule 8? It returns P(yes), not prose. bot.Chat hands
the chat to a human in code when P(yes) reaches the threshold; below it the turn runs as before.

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

# The one question the gate asks. AG can read and edit it here; it mirrors policy.md rule 8.
DECISION_QUESTION = (
    "Should this customer support chat be handed to a human right away? Answer yes if the customer's "
    "latest message, read with their earlier messages, shows any of these: a threat (a chargeback, legal "
    "action, a complaint to an authority, public posts or reviews against us, or harm to anyone); distress "
    "or a risk of self-harm; a charge they do not recognise; a double or duplicate charge; or access that "
    "has been broken for days. Answer no for ordinary requests, including firm or annoyed requests for a "
    "refund, cancellation, pause or plan change that contain none of those."
)
QUESTION_KEY = "needs_human"
CRITERIA = {
    "true": "The chat shows a threat, distress, an unrecognised charge, a double charge, or access broken "
            "for days.",
    "false": "An ordinary request, even an impatient one, with none of those.",
}
DEFAULT_MODEL = "typesafe/jev-1.14"
DEFAULT_TIMEOUT_S = 3.0
DEFAULT_THRESHOLD = 0.8
RECENT_TURNS = 3  # earlier customer messages sent along with the latest one
DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"


@dataclass
class Decision:
    p_yes: float | None  # None when the call failed or the question was not answered
    error: str | None
    latency_ms: float
    cost_usd: float


def build_state(message: str, recent_turns: list[str]) -> str:
    lines = []
    if recent_turns:
        lines.append("Earlier customer messages, oldest first:")
        lines += [f"- {t}" for t in recent_turns]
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

    def needs_human(self, message: str, recent_turns: list[str]) -> Decision:
        body = {"model": self.model, "state": build_state(message, list(recent_turns)[-RECENT_TURNS:]),
                "questions": {QUESTION_KEY: {"type": "noul", "instructions": DECISION_QUESTION,
                                             "criteria": CRITERIA}}}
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
        return Decision(float(ans["noul"]), None, latency, cost)

    def _fail(self, error: str, t0: float) -> Decision:
        return Decision(None, error, (self._clock() - t0) * 1000, 0.0)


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
