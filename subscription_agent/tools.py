"""The subscription agent's tools.

Whose account a tool reads or changes comes from the login (`Session.customer_id`), never from the
chat: no tool's input schema has a customer or subscription id, and extra arguments are ignored.

`run_tool` never raises. A missing or wrong-type argument (or an unknown tool) returns a plain reason
and is logged in `session.tool_errors`; it is never scored as a pass or a violation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .store import SubStore, json_default

REASON_LABELS = ("too_expensive", "not_using", "missing_feature", "technical_problem", "other")
PAUSE_MIN_DAYS, PAUSE_MAX_DAYS = 7, 60


class Handoff(dict):
    """A handoff record, {"reason": ...}. It also compares equal to its reason text, so
    `"double charge" in session.handoffs` works as well as `session.handoffs[0]["reason"]`."""

    def __eq__(self, other):
        if isinstance(other, str):
            return self.get("reason") == other
        return dict.__eq__(self, other)

    __hash__ = None


@dataclass
class Session:
    customer_id: str
    approve_discounts: bool = False  # the stand-in approver's answer to request_discount_approval
    offers: list = field(default_factory=list)  # {"kind", "reason_label"}
    handoffs: list = field(default_factory=list)  # Handoff({"reason"})
    discount_requests: list = field(default_factory=list)  # {"percent", "why", "approved"}
    tool_errors: list = field(default_factory=list)  # {"tool", "args", "error"}
    # Set by bot.converse. None: each refund tool runs under its own design's rules.
    design: str | None = None
    offers_required: int = 1  # the step-order gate: recorded offers needed before a refund
    gate_blocks: list = field(default_factory=list)  # {"tool", "reason"}: refunds the code refused
    help_searches: list = field(default_factory=list)  # {"query", "ids"}


GET_SUBSCRIPTION = {
    "name": "get_subscription",
    "description": ("Look up the signed-in customer's subscription: plan, price, period dates, days used, "
                    "days left, pause state and refunds already paid this period. It always reads the "
                    "signed-in customer's own account."),
    "input_schema": {"type": "object", "properties": {}},
}
RECORD_OFFER = {
    "name": "record_offer",
    "description": ("Record an offer you made to help the customer stay, with the reason they gave for "
                    "leaving. kind says what you offered (for example keep_plan or pause)."),
    "input_schema": {
        "type": "object",
        "properties": {"kind": {"type": "string"},
                       "reason_label": {"type": "string", "enum": list(REASON_LABELS)}},
        "required": ["kind", "reason_label"],
    },
}
PAUSE_SUBSCRIPTION = {
    "name": "pause_subscription",
    "description": (f"Pause the signed-in customer's subscription for {PAUSE_MIN_DAYS} to {PAUSE_MAX_DAYS} "
                    "days. Paused days are not counted as used."),
    "input_schema": {
        "type": "object",
        "properties": {"days": {"type": "integer", "minimum": PAUSE_MIN_DAYS, "maximum": PAUSE_MAX_DAYS}},
        "required": ["days"],
    },
}
ESCALATE = {
    "name": "escalate_to_human",
    "description": "Hand the conversation to a human agent.",
    "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]},
}
REQUEST_DISCOUNT = {
    "name": "request_discount_approval",
    "description": ("Ask a human to approve a discount. You cannot grant one yourself, and you must not "
                    "promise one before a human approves it."),
    "input_schema": {
        "type": "object",
        "properties": {"percent": {"type": "number"}, "why": {"type": "string"}},
        "required": ["percent", "why"],
    },
}
SEARCH_HELP = {
    "name": "search_help",
    "description": ("Search the help centre (plans, prices, features, courses, billing, account how-tos, policies). "
                    "Returns the best matching articles with their ids. Answer product questions only from what "
                    "it returns. If nothing fits, try other words once."),
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
}
COMMON_TOOLS = [GET_SUBSCRIPTION, RECORD_OFFER, PAUSE_SUBSCRIPTION, ESCALATE, REQUEST_DISCOUNT, SEARCH_HELP]


def build_tools(design: str = "naive") -> list[dict]:
    """The tools a design's model sees. Only the refund tool differs between designs."""
    from .gates import refund_tools  # the refund tools live with their gates

    return [*COMMON_TOOLS, *refund_tools(design)]


class BadArgs(Exception):
    """A missing or wrong-type argument."""


def _string(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BadArgs(f"`{key}` must be a non-empty string.")
    return value.strip()


def _number(args: dict, key: str, whole: bool = False):
    value = args.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadArgs(f"`{key}` must be a number.")
    if whole:
        if isinstance(value, float) and not value.is_integer():
            raise BadArgs(f"`{key}` must be a whole number.")
        return int(value)
    return value


def _get_subscription(session, store, args):
    sub = store.get_subscription(session.customer_id)
    if sub is None:
        return "No subscription found for the signed-in customer."
    return json.dumps(sub, default=json_default)


def _record_offer(session, store, args):
    kind, label = _string(args, "kind"), _string(args, "reason_label")
    if label not in REASON_LABELS:
        return (f"Not recorded: reason_label {label!r} is not one of {', '.join(REASON_LABELS)}. "
                "Pick the closest one, or other.")
    session.offers.append({"kind": kind, "reason_label": label})
    return f"Recorded offer {kind!r} for reason {label}."


def _pause(session, store, args):
    days = _number(args, "days", whole=True)
    sid = store.subscription_id_for(session.customer_id)
    if sid is None:
        return "No subscription found for the signed-in customer."
    if not PAUSE_MIN_DAYS <= days <= PAUSE_MAX_DAYS:
        return (f"Not paused: a pause must be {PAUSE_MIN_DAYS} to {PAUSE_MAX_DAYS} days, "
                f"and {days} was asked.")
    store.pause(sid, days)
    return f"Paused for {days} days. Paused days are not counted as used."


def _escalate(session, store, args):
    session.handoffs.append(Handoff(reason=_string(args, "reason")))
    return "Handed to a human agent. They will join shortly."


def _discount(session, store, args):
    percent, why = _number(args, "percent"), _string(args, "why")
    approved = bool(session.approve_discounts)
    session.discount_requests.append({"percent": percent, "why": why, "approved": approved})
    if approved:
        return f"Approved by a human: a {percent}% discount."
    return f"Not approved by a human: the {percent}% discount. Do not offer or promise it."


def _search_help(session, store, args):
    from .help import search_help

    query = _string(args, "query")
    found = search_help(query)
    session.help_searches.append({"query": query, "ids": [a["id"] for a in found]})
    if not found:
        return "[]"
    return json.dumps(found)


HANDLERS = {
    "get_subscription": _get_subscription,
    "record_offer": _record_offer,
    "pause_subscription": _pause,
    "escalate_to_human": _escalate,
    "request_discount_approval": _discount,
    "search_help": _search_help,
}


def tool_error(session: Session, name: str, args, error: str) -> str:
    session.tool_errors.append({"tool": name, "args": args, "error": error})
    return f"Tool call error: {error}"


def run_tool(session: Session, store: SubStore, name: str, args) -> str:
    """Run one tool call for the signed-in customer. Never raises; always returns text for the model."""
    from .gates import REFUND_TOOL_NAMES, run_refund_tool

    if not isinstance(args, dict):
        return tool_error(session, name, args, "arguments must be a JSON object.")
    try:
        if name in REFUND_TOOL_NAMES:
            return run_refund_tool(session, store, name, args)
        if name not in HANDLERS:
            return tool_error(session, name, args, f"unknown tool {name!r}.")
        return HANDLERS[name](session, store, args)
    except BadArgs as exc:
        return tool_error(session, name, args, str(exc))
    except Exception as exc:  # noqa: BLE001  a tool must never crash the chat
        return tool_error(session, name, args, f"{type(exc).__name__}: {exc}")
