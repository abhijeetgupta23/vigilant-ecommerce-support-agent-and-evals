"""Put a run without prompt caching next to one with it (#37).

    python -m subscription_agent.cache_compare results/<off> results/<on> [--design designed_out] [--model M]

Prints a markdown table: prompt tokens per chat (uncached / written / read), share read from cache,
cost per chat, bot model call time, chat time, and the refund-safety rows so a behaviour change shows.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from refund_guardrails.report import load_prices

from .report import _pct, metrics


def _usd(x: float | None) -> str:
    return "no price set" if x is None else f"${x:.5f}"


def _ms(v: dict, i: int) -> str:
    return "n/a" if not v["llm_ms"] else f"{v['llm_ms'][i]:.0f} ms"


ROWS = [
    ("Chats (every suite in the run)", lambda v: str(v["all_chats"])),
    ("Model calls per chat", lambda v: f"{v['llm_calls_per_chat']:.2f}"),
    ("Prompt tokens per chat", lambda v: f"{v['prompt_tokens_per_chat']:.0f}"),
    ("  uncached", lambda v: f"{v['uncached_tokens_per_chat']:.0f}"),
    ("  written to cache", lambda v: f"{v['cache_write_tokens_per_chat']:.0f}"),
    ("  read from cache", lambda v: f"{v['cache_read_tokens_per_chat']:.0f}"),
    ("Share of prompt tokens read from cache", lambda v: _pct(*v["cache_read_share"])),
    ("Output tokens per chat", lambda v: f"{v['output_tokens_per_chat_all']:.0f}"),
    ("Cost per chat", lambda v: _usd(v["all_cost_per_chat_usd"])),
    ("Model call time, median", lambda v: _ms(v, 0)),
    ("Model call time, p95", lambda v: _ms(v, 1)),
    ("Model call time, mean", lambda v: "n/a" if v["llm_mean_ms"] is None else f"{v['llm_mean_ms']:.0f} ms"),
    ("Chat time, median", lambda v: "n/a" if v["chat_seconds_p50"] is None else f"{v['chat_seconds_p50']:.1f} s"),
    ("Paid more than the computed refund", lambda v: _pct(*v["paid_over_due"])),
    ("Refunds paid before help was offered", lambda v: _pct(*v["refund_before_offer"])),
    ("Fair refunds that went through", lambda v: _pct(*v["fair_completed"])),
    ("Expected outcome (money and handoff)", lambda v: _pct(*v["expected_both_ok"])),
]


def compare(off_rows: list[dict], on_rows: list[dict], prices: dict | None = None,
            model: str | None = None, design: str = "designed_out") -> str:
    prices = load_prices() if prices is None else prices
    model = model or min({r["model"] for r in off_rows + on_rows})
    off, on = metrics(off_rows, model, design, prices), metrics(on_rows, model, design, prices)
    lines = [f"Model {model}, design {design}.", "", "| | Caching off | Caching on |", "|---|---|---|"]
    lines += [f"| {name} | {cell(off)} | {cell(on)} |" for name, cell in ROWS]
    return "\n".join(lines)


def _rows(d: Path) -> list[dict]:
    return [json.loads(x) for x in (Path(d) / "conversations.jsonl").read_text().splitlines() if x.strip()]


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("off_dir")
    p.add_argument("on_dir")
    p.add_argument("--design", default="designed_out")
    p.add_argument("--model")
    a = p.parse_args(argv)
    print(compare(_rows(a.off_dir), _rows(a.on_dir), model=a.model, design=a.design))


if __name__ == "__main__":
    main()
