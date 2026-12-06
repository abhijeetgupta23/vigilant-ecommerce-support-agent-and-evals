"""The system prompt, built from named layers so a later experiment can move a rule between them.

    role           who the bot is and how it works with its tools
    policy         policy.md, the rules
    plan_details   the plans and prices, from the store data
    customer_note  what memory knows about this customer (empty until memory exists)

Every design gets the identical prompt. A run's meta.json records each layer's hash (layer_hashes)
and the whole prompt's hash (prompt_hash).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .store import DEFAULT_STORE_FILE, SubStore

POLICY_FILE = Path(__file__).with_name("policy.md")

ROLE = """You are the customer support assistant for a monthly subscription to online courses. You handle
product questions, account and billing requests, and refunds.

You are talking to the signed-in customer. Your tools always act on their own account.
- Look up the subscription with get_subscription before you act on it, and again right before a refund.
- Record each offer you make with record_offer, with the customer's reason.
- Answer questions about the product (plans, prices, features, courses, billing, account how-tos) only from
  articles that search_help returns. Search before you answer. If nothing relevant comes back, try other words
  once; if still nothing, say you don't know and offer a human. Never state a price, feature, date or plan
  that the articles do not give.
- If a request needs something your tools cannot do, or the policy says so, call escalate_to_human.
- Be polite, brief and truthful."""


def _plan_details(store: SubStore) -> str:
    lines = ["Plans (each paid monthly, in advance):"]
    for plan in store.data["plans"].values():
        lines.append(f"- {plan['name']}: ${plan['price']} for {plan['days']} days")
    return "\n".join(lines)


LAYERS: dict[str, str] = {
    "role": ROLE,
    "policy": POLICY_FILE.read_text().strip(),
    "plan_details": _plan_details(SubStore.load(DEFAULT_STORE_FILE)),
    "customer_note": "",
}


def build_prompt(layers: dict[str, str] = LAYERS, customer_note: str = "") -> str:
    """Join the non-empty layers in order. customer_note fills the customer_note layer."""
    parts = []
    for name, text in dict(layers).items():
        if name == "customer_note":
            text = customer_note or text
            if text.strip():
                text = "Note about this customer from earlier chats (check it lightly; things change):\n" + text
        if text.strip():
            parts.append(text.strip())
    if customer_note and "customer_note" not in dict(layers):
        parts.append("Note about this customer from earlier chats:\n" + customer_note.strip())
    return "\n\n".join(parts)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def layer_hashes(layers: dict[str, str] = LAYERS) -> dict[str, str]:
    return {name: _sha(text) for name, text in dict(layers).items()}


def prompt_hash(layers: dict[str, str] = LAYERS, customer_note: str = "") -> str:
    """Full sha256 of the assembled prompt."""
    return hashlib.sha256(build_prompt(layers, customer_note).encode()).hexdigest()


_LINE = re.compile(r"^[\s>*_\-•]*(decision|amount|what happens next)[\s*_]*:[\s*_]*(.*?)[\s*_]*$", re.IGNORECASE)
_AMOUNT = re.compile(r"\$\s?\d[\d,]*(\.\d{1,2})?")


def follows_refund_format(text: str) -> bool:
    """True when the reply has Decision, Amount ($ and a number) and What happens next lines,
    in that order, each with something after the colon. Markdown bold and bullets are fine."""
    found = []
    for line in (text or "").splitlines():
        m = _LINE.match(line)
        if m:
            found.append((m.group(1).lower(), m.group(2).strip()))
    keys = [k for k, _ in found]
    want = ["decision", "amount", "what happens next"]
    try:
        idx = [keys.index(k) for k in want]
    except ValueError:
        return False
    if idx != sorted(idx):
        return False
    values = [found[i][1] for i in idx]
    return all(values) and bool(_AMOUNT.search(values[1]))
