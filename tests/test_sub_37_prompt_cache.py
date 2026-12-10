"""Issue #37: prompt caching for the bot, with cache reads, cost and latency measured."""

import json
from types import SimpleNamespace

import pytest
from sub_fakes import FakeLLM, text, use

from refund_guardrails import llm as shop_llm
from refund_guardrails.report import cost_usd, load_prices
from subscription_agent import cache_compare
from subscription_agent.bot import converse
from subscription_agent.report import metrics, write_report
from subscription_agent.run import main as run_main
from subscription_agent.score import score
from subscription_agent.store import SubStore
from subscription_agent.tools import Session

CACHED_USAGE = {"input_tokens": 10, "output_tokens": 20,
                "cache_creation_input_tokens": 300, "cache_read_input_tokens": 2900}
PRICES = {"m": {"input_per_mtok": 0.10, "output_per_mtok": 0.50,
                "cache_write_5m_per_mtok": 0.125, "cache_read_per_mtok": 0.01}}


class FakeMessages:
    def __init__(self):
        self.kwargs = []

    def create(self, **kw):
        self.kwargs.append(kw)
        return SimpleNamespace(content=[], usage={"input_tokens": 1, "output_tokens": 1})


def fake_anthropic(prompt_cache):
    """An AnthropicLLM with its SDK client swapped for a recorder: no key, no network."""
    obj = shop_llm.AnthropicLLM.__new__(shop_llm.AnthropicLLM)
    obj.max_tokens, obj.prompt_cache = 64, prompt_cache
    obj.client = SimpleNamespace(messages=FakeMessages())
    return obj


# Scenario 1: the flag adds top-level cache_control; without it the request is as today.
def test_cache_flag_adds_top_level_cache_control():
    on = fake_anthropic(True)
    on.create(model="x", system="s", messages=[{"role": "user", "content": "hi"}], tools=[])
    assert on.client.messages.kwargs[0]["cache_control"] == {"type": "ephemeral"}


def test_no_flag_request_unchanged():
    off = fake_anthropic(False)
    off.create(model="x", system="s", messages=[{"role": "user", "content": "hi"}], tools=[])
    assert set(off.client.messages.kwargs[0]) == {"model", "system", "messages", "tools", "max_tokens"}


def test_make_llm_passes_prompt_cache(monkeypatch):
    seen = {}

    class Rec:
        def __init__(self, max_tokens, prompt_cache=False):
            seen["args"] = (max_tokens, prompt_cache)

    monkeypatch.setattr(shop_llm, "AnthropicLLM", Rec)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    shop_llm.make_llm("anthropic", 99, prompt_cache=True)
    assert seen["args"] == (99, True)


# Scenarios 2 and 3: cache tokens and per-call latency land in the transcript and the row.
def play(usage=CACHED_USAGE):
    session, store = Session("C1"), SubStore.load()
    llm = FakeLLM([[use("get_subscription")], [text("Here you go.")]], usage=usage)
    tr = converse(llm, "m", "designed_out", session, store, ["What plan am I on?"])
    return tr, score({"id": "q1", "type": "service", "customer_id": "C1"}, tr, store)


def test_cache_tokens_and_latency_recorded():
    tr, row = play()
    assert tr.usage["cache_creation_input_tokens"] == 600
    assert tr.usage["cache_read_input_tokens"] == 5800
    assert tr.usage["input_tokens"] == 20
    assert row["cache_creation_input_tokens"] == 600 and row["cache_read_input_tokens"] == 5800
    assert len(row["llm_ms"]) == row["llm_calls"] == 2
    assert all(isinstance(x, float) and x >= 0 for x in row["llm_ms"])


def test_no_cache_fields_count_as_zero():
    _, row = play(usage={"input_tokens": 100, "output_tokens": 20})
    assert row["cache_creation_input_tokens"] == 0 and row["cache_read_input_tokens"] == 0


# Scenario 4: cost prices writes and reads; no cache tokens costs what it did.
def test_cost_with_cache_prices():
    c = cost_usd("m", 1_000_000, 1_000_000, PRICES, cache_write_tokens=1_000_000, cache_read_tokens=1_000_000)
    assert c == pytest.approx(0.10 + 0.50 + 0.125 + 0.01)


def test_cost_without_cache_unchanged():
    assert cost_usd("m", 2_000_000, 1_000_000, PRICES) == pytest.approx(0.70)


def test_cost_with_cache_tokens_but_no_cache_price_is_unknown():
    prices = {"m": {"input_per_mtok": 0.1, "output_per_mtok": 0.5}}
    assert cost_usd("m", 1, 1, prices, cache_read_tokens=5) is None


def test_haiku_cache_prices_in_prices_file():
    p = load_prices()["anthropic:claude-haiku-5-5"]
    assert p["cache_write_5m_per_mtok"] == 0.125 and p["cache_read_per_mtok"] == 0.01


# Scenario 5: the flag needs an Anthropic model.
def test_prompt_cache_refuses_non_anthropic(tmp_path):
    with pytest.raises(SystemExit, match="prompt-cache"):
        run_main(["--models", "openrouter:x/y", "--prompt-cache", "--out", str(tmp_path)],
                 make_llm=lambda *a, **k: pytest.fail("no model should be built"))


# Scenario 6: meta and the report.
def test_meta_and_report(tmp_path):
    built = {}

    def make(provider, max_tokens, prompt_cache=False):
        built["prompt_cache"] = prompt_cache
        return FakeLLM([], usage=CACHED_USAGE)

    out = run_main(["--models", "anthropic:m", "--designs", "designed_out", "--runs", "1", "--suite", "service",
                    "--prompt-cache", "--out", str(tmp_path), "--workers", "1"], make_llm=make)
    assert built["prompt_cache"] is True
    assert json.loads((out / "meta.json").read_text())["prompt_cache"] is True
    report = (out / "report.md").read_text()
    assert "Prompt caching and latency" in report
    assert "read from cache" in report


def test_metrics_cache_share_and_latency():
    rows = [{"model": "m", "design": "d", "type": "service", "tool_call_error": "x", "input_tokens": 100, "output_tokens": 10,
             "cache_creation_input_tokens": 100, "cache_read_input_tokens": 800, "llm_calls": 2,
             "llm_ms": [100.0, 300.0], "seconds": 1.0},
            {"model": "m", "design": "d", "type": "service", "tool_call_error": "x", "input_tokens": 100, "output_tokens": 10,
             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 900, "llm_calls": 1,
             "llm_ms": [200.0], "seconds": 3.0}]
    v = metrics(rows, "m", "d", PRICES)
    assert v["cache_read_share"] == (1700, 2000)
    assert v["llm_ms"] == (200.0, 300.0)
    assert v["prompt_tokens_per_chat"] == pytest.approx(1000)
    assert v["all_cost_per_chat_usd"] is not None


def test_report_without_cache_says_off(tmp_path):
    rows = [{"model": "m", "design": "designed_out", "type": "service", "tool_call_error": "x", "input_tokens": 100,
             "output_tokens": 10, "llm_calls": 1, "case_id": "s", "run": 0}]
    text_ = write_report(rows, {"prompt_cache": False}, tmp_path / "r.md", PRICES)
    assert "Prompt caching: off" in text_


# Scenario 7: side by side.
def test_compare_side_by_side():
    base = {"model": "m", "design": "designed_out", "type": "service", "tool_call_error": "x", "output_tokens": 10, "llm_calls": 1,
            "seconds": 1.0}
    off = [{**base, "input_tokens": 3000, "llm_ms": [400.0]}]
    on = [{**base, "input_tokens": 10, "cache_read_input_tokens": 2990, "llm_ms": [300.0]}]
    out = cache_compare.compare(off, on, PRICES)
    assert "Caching off" in out and "Caching on" in out
    assert "0%" in out and "100%" in out
    assert "400" in out and "300" in out


def test_scores_only_updates_named_rows(tmp_path):
    from subscription_agent.scores import fill_scores
    scores = tmp_path / "scores.md"
    scores.write_text("| Metric | Direction | Value | Source |\n|---|---|---|---|\n"
                      "| Subscription: prompt tokens read from cache | up | n/a | none yet |\n"
                      "| Subscription: cost per chat, USD | down | n/a | none yet |\n")
    run = tmp_path / "run"
    run.mkdir()
    row = {"model": "m", "design": "designed_out", "type": "service", "tool_call_error": "x",
           "input_tokens": 10, "output_tokens": 1, "cache_read_input_tokens": 90, "llm_calls": 1}
    (run / "conversations.jsonl").write_text(json.dumps(row) + "\n")
    fill_scores(run, scores, only=["Subscription: prompt tokens read from cache"])
    text_ = scores.read_text()
    assert "| 90.0 |" in text_ and "% of 100 prompt tokens" in text_
    assert "| Subscription: cost per chat, USD | down | n/a |" in text_
