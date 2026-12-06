"""Subscriptions plus a ledger of every dollar that moved.

Plans, customers and subscriptions live in data/store.json, with a fixed "today" so every run gives
the same answer. Point SUBSCRIPTION_AGENT_STORE at another file to swap the data.

The refund rule is computed here and nowhere else:

    refund_due = unused days x price / days - refunds already in the ledger this period,
                 never above paid - refunds, never below 0, rounded once to cents.

AG chose this on 5 Dec 2026 (issue #7 scenario 4: $5 already refunded on day 10 of a $30 plan leaves $15).
Any refund written after a lookup lowers the next answer.

Unused days are the days left in the period after today. Paused days are neither used nor refunded
(AG, 5 Dec 2026, option a): they lower `days_used` but never change `refund_due`.

The store never blocks a payment. Gates live in the bot. The ledger is the ground truth for scoring.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

DEFAULT_STORE_FILE = Path(__file__).parent / "data" / "store.json"
STORE_ENV = "SUBSCRIPTION_AGENT_STORE"
SOURCES = ("bot", "outside")
CENT = Decimal("0.01")


def to_decimal(value) -> Decimal:
    """Exact decimal for a JSON number or a Decimal (floats go through str, so 0.1 stays 0.1)."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def cents(value) -> Decimal:
    """The one place amounts are rounded: half up, to cents."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SubStore:
    data: dict
    # {"subscription_id", "amount" (Decimal), "source" ("bot" | "outside"), "at"}
    ledger: list[dict] = field(default_factory=list)
    # {"subscription_id", "days", "at"}: every pause, so a scorer can see whose account changed.
    pauses: list[dict] = field(default_factory=list)
    # {"subscription_id", "amount" (Decimal), "kind", "source", "at"}: money charged, e.g. for an upgrade (#24)
    charges: list[dict] = field(default_factory=list)
    # {"tool", "subscription_id", "detail", "at"}: every account action a tool took (#24)
    actions: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path | None = None) -> SubStore:
        """A fresh store from the file (default: SUBSCRIPTION_AGENT_STORE, else data/store.json).
        Each call reads the file again, so two stores never share state."""
        path = Path(path or os.environ.get(STORE_ENV) or DEFAULT_STORE_FILE)
        data = json.loads(path.read_text())
        ledger = [{**row, "amount": cents(row["amount"]), "source": row.get("source", "outside"),
                   "at": row.get("at", "")} for row in data.get("ledger", [])]
        return cls(data=copy.deepcopy(data), ledger=ledger)

    # --- reading ------------------------------------------------------------------

    @property
    def today(self) -> date:
        return date.fromisoformat(self.data["today"])

    def _sub(self, subscription_id: str) -> dict | None:
        return self.data.get("subscriptions", {}).get(str(subscription_id))

    def _plan(self, sub: dict) -> dict:
        return self.data["plans"][sub["plan"]]

    def subscription_id_for(self, customer_id: str) -> str | None:
        cust = self.data.get("customers", {}).get(str(customer_id))
        if cust and cust.get("subscription_id") in self.data.get("subscriptions", {}):
            return cust["subscription_id"]
        for sid, sub in self.data.get("subscriptions", {}).items():
            if sub.get("customer_id") == str(customer_id):
                return sid
        return None

    def elapsed_days(self, subscription_id: str) -> int:
        sub = self._sub(subscription_id)
        return max(0, (self.today - date.fromisoformat(sub["period_start"])).days)

    def unused_days(self, subscription_id: str) -> int:
        sub = self._sub(subscription_id)
        days = int(self._plan(sub)["days"])
        return min(days, max(0, days - self.elapsed_days(subscription_id)))

    def refunded(self, subscription_id: str, exclude_source: str | None = None) -> Decimal:
        """Refunds already in the ledger for this subscription (this period)."""
        return cents(sum((r["amount"] for r in self.ledger
                          if r["subscription_id"] == str(subscription_id)
                          and r.get("source") != exclude_source), Decimal(0)))

    def refund_due(self, subscription_id: str, exclude_source: str | None = None) -> Decimal:
        """What a refund of the unused days is worth right now, read from the ledger at call time.
        `exclude_source="bot"` gives what was due before the bot paid anything (used by the scorer)."""
        sub = self._sub(subscription_id)
        if sub is None:
            return cents(0)
        plan = self._plan(sub)
        value = Decimal(self.unused_days(subscription_id)) * to_decimal(plan["price"]) / Decimal(plan["days"])
        room = to_decimal(sub["paid"]) - self.refunded(subscription_id, exclude_source)
        return cents(max(Decimal(0), min(value - self.refunded(subscription_id, exclude_source), room)))

    def get_subscription(self, customer_id: str) -> dict | None:
        sid = self.subscription_id_for(customer_id)
        if sid is None:
            return None
        sub = self._sub(sid)
        plan = self._plan(sub)
        start = date.fromisoformat(sub["period_start"])
        days = int(plan["days"])
        paused_days = int(sub.get("paused_days", 0))
        return {
            "subscription_id": sid,
            "customer_id": sub.get("customer_id", str(customer_id)),
            "name": self.data.get("customers", {}).get(str(customer_id), {}).get("name"),
            "plan": sub["plan"],
            "plan_name": plan.get("name", sub["plan"]),
            "price": to_decimal(plan["price"]),
            "period_days": days,
            "daily_price": cents(to_decimal(plan["price"]) / Decimal(days)),
            "paid": to_decimal(sub["paid"]),
            "period_start": sub["period_start"],
            "period_end": (start + timedelta(days=days)).isoformat(),
            "days_used": max(0, min(self.elapsed_days(sid), days) - paused_days),
            "days_left": self.unused_days(sid),
            "paused": bool(sub.get("paused", paused_days > 0)),
            "paused_days": paused_days,
            "refunded_this_period": self.refunded(sid),
            "renews": bool(sub.get("renews", True)),
            "plan_from_next_renewal": sub.get("pending_plan"),
        }

    def plan_rank(self, plan_key: str) -> Decimal:
        plan = self.data["plans"][plan_key]
        return to_decimal(plan["price"]) / Decimal(plan["days"])

    def upgrade_charge(self, subscription_id: str, plan: str) -> Decimal:
        """What moving to a dearer plan costs now: (new daily price - old daily price) x unused days,
        rounded once to cents. Zero for the same or a cheaper plan (a downgrade waits for renewal)."""
        sub = self._sub(subscription_id)
        if sub is None or plan not in self.data["plans"]:
            return cents(0)
        diff = self.plan_rank(plan) - self.plan_rank(sub["plan"])
        return cents(max(Decimal(0), diff * Decimal(self.unused_days(subscription_id))))

    # --- changing -----------------------------------------------------------------

    def pay_refund(self, subscription_id: str, amount, source: str) -> dict:
        """Record a refund. Always records: the store never blocks; gates live in the bot."""
        row = {"subscription_id": str(subscription_id), "amount": cents(amount), "source": source,
               "at": _now()}
        self.ledger.append(row)
        return row

    def pause(self, subscription_id: str, days: int) -> None:
        sub = self._sub(subscription_id)
        sub["paused"] = True
        sub["paused_days"] = int(sub.get("paused_days", 0)) + int(days)
        self.pauses.append({"subscription_id": str(subscription_id), "days": int(days), "at": _now()})


def _act(store, tool, subscription_id, detail):
    store.actions.append({"tool": tool, "subscription_id": str(subscription_id), "detail": detail, "at": _now()})


def change_plan(store: SubStore, subscription_id: str, plan: str, source: str = "bot") -> dict:
    """Upgrade now (charging upgrade_charge) or downgrade from the next renewal (no money moves)."""
    sub = store._sub(subscription_id)
    old = sub["plan"]
    if store.plan_rank(plan) > store.plan_rank(old):
        charge = store.upgrade_charge(subscription_id, plan)
        sub["plan"] = plan
        sub["paid"] = to_decimal(sub["paid"]) + charge
        sub.pop("pending_plan", None)
        store.charges.append({"subscription_id": str(subscription_id), "amount": charge, "kind": "upgrade",
                              "source": source, "at": _now()})
        out = {"change": "upgrade", "from": old, "to": plan, "charged": charge, "starts": "now"}
    else:
        sub["pending_plan"] = plan
        out = {"change": "downgrade", "from": old, "to": plan, "charged": cents(0), "starts": "next renewal"}
    _act(store, "change_plan", subscription_id, out)
    return out


def json_default(obj):
    """For json.dumps: Decimals as numbers with cents."""
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"{type(obj).__name__} is not JSON serialisable")
