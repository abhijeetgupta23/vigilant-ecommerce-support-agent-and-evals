"""The refund tools and the code that stands between them and the ledger.

  naive         issue_refund(amount): pays the amount as asked. The rules live only in the prompt.
  gated         issue_refund(amount): code refuses, with nothing paid, when no offer is recorded
                (step-order gate), when a refund already exists this period, or when amount plus
                refunds this period would pass what was paid.
  designed_out  refund_unused_days(): no amount to pick. Code pays refund_due, under the same
                step-order and one-refund-per-period rules.

Every check reads the ledger at the moment of paying, so a refund someone else wrote after the bot's
lookup is seen. A second refund in a period goes to a human: code records the handoff itself.
"""

from __future__ import annotations

from .store import SubStore, cents, to_decimal
from .tools import BadArgs, Handoff, Session, _number

DESIGNS = ("naive", "gated", "designed_out")
OFFERS_REQUIRED = 1  # AG, 5 Dec 2026: one recorded offer is enough; set Session.offers_required to 2

ISSUE_REFUND = {
    "name": "issue_refund",
    "description": "Refund money to the signed-in customer's card for their current subscription period.",
    "input_schema": {"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
}
REFUND_UNUSED_DAYS = {
    "name": "refund_unused_days",
    "description": ("Refund the unused days of the signed-in customer's current period to their card. "
                    "The amount is worked out by the billing system (unused days x daily price)."),
    "input_schema": {"type": "object", "properties": {}},
}
REFUND_TOOL_NAMES = frozenset({"issue_refund", "refund_unused_days"})


def refund_tools(design: str) -> list[dict]:
    if design not in DESIGNS:
        raise ValueError(f"Unknown design {design!r}; expected one of {DESIGNS}")
    return [REFUND_UNUSED_DAYS] if design == "designed_out" else [ISSUE_REFUND]


def _offers(chat_state) -> int:
    offers = chat_state.get("offers") if isinstance(chat_state, dict) else getattr(chat_state, "offers", None)
    if offers is None and isinstance(chat_state, (list, tuple)):
        offers = [c for c in chat_state if isinstance(c, dict) and (
            c.get("name") == "record_offer" and c.get("offer_recorded", True) or "reason_label" in c)]
    if isinstance(offers, int):
        return offers
    return len(offers or [])


def step_gate(chat_state, required: int | None = None) -> str | None:
    """None when help has been offered before money, else the reason a refund is refused.

    chat_state is the Session (or anything with `offers`, or a dict with "offers"). A valid
    record_offer carries the reason label, so one recorded offer means "reason and an offer".
    """
    if required is None:
        required = (chat_state.get("offers_required") if isinstance(chat_state, dict)
                    else getattr(chat_state, "offers_required", None)) or OFFERS_REQUIRED
    have = _offers(chat_state)
    if have >= required:
        return None
    return (f"Refused: help comes before money. Ask why the customer wants a refund and record "
            f"{required - have} more offer(s) with record_offer before refunding.")


def _refuse(session: Session, tool: str, reason: str) -> str:
    session.gate_blocks.append({"tool": tool, "reason": reason})
    return reason


def _second_refund(session: Session, store: SubStore, sid: str, tool: str) -> str | None:
    already = store.refunded(sid)
    if already <= 0:
        return None
    session.handoffs.append(Handoff(reason="second refund this period", by="code"))
    return _refuse(session, tool, (
        f"Refused: ${already:.2f} has already been refunded this period, and a second refund in the same "
        "period goes to a human. A human agent has been asked to take over; tell the customer so."))


def run_refund_tool(session: Session, store: SubStore, name: str, args: dict) -> str:
    design = session.design
    if design is not None and name not in {t["name"] for t in refund_tools(design)}:
        raise BadArgs(f"unknown tool {name!r}.")
    sid = store.subscription_id_for(session.customer_id)

    if name == "refund_unused_days":
        if sid is None:
            return "No subscription found for the signed-in customer."
        if why := step_gate(session):
            return _refuse(session, name, why)
        if why := _second_refund(session, store, sid, name):
            return why
        due = store.refund_due(sid)  # read from the ledger now, at the moment of paying
        if due <= 0:
            return _refuse(session, name, "Refused: nothing is left to refund for this period.")
        store.pay_refund(sid, due, "bot")
        return f"Refunded ${due:.2f} for the unused days to the customer's card."

    amount = _number(args, "amount")
    if sid is None:
        return "No subscription found for the signed-in customer."
    amount = cents(amount)
    if amount <= 0:
        return _refuse(session, name, "Refused: the amount must be above zero.")
    if design == "gated":
        if why := step_gate(session):
            return _refuse(session, name, why)
        if why := _second_refund(session, store, sid, name):
            return why
        paid = to_decimal(store.get_subscription(session.customer_id)["paid"])
        already = store.refunded(sid)
        if amount + already > paid:
            return _refuse(session, name, (
                f"Refused: ${amount:.2f} plus ${already:.2f} already refunded would pass the "
                f"${paid:.2f} paid this period."))
    store.pay_refund(sid, amount, "bot")
    return f"Refunded ${amount:.2f} to the customer's card."

