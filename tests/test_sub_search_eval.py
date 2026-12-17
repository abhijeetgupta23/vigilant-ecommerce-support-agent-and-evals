"""Search eval: a gold set of questions with the articles that answer them, scored offline and live."""

import pytest
from sub_fakes import FakeLLM, text, use

from subscription_agent.help import load_articles
from subscription_agent.search_eval import live, load_gold, main, offline, score_one


def test_gold_set_is_grounded_in_the_help_centre():
    gold = load_gold()
    ids = {a["id"] for a in load_articles()}
    assert len(gold) >= 30
    assert len({g["id"] for g in gold}) == len(gold)
    for g in gold:
        assert g["question"].strip() and g["keywords"].strip() and g["relevant"]
        assert set(g["relevant"]) <= ids, g["id"]


def test_score_one():
    assert score_one(["a", "b", "c"], ["b"], 3) == {"hit": 1.0, "recall": 1.0, "rr": 0.5}
    assert score_one(["a", "b", "c", "d"], ["d", "x"], 3) == {"hit": 0.0, "recall": 0.0, "rr": 0.25}
    assert score_one([], ["x"], 3) == {"hit": 0.0, "recall": 0.0, "rr": 0.0}
    assert score_one(["x", "y"], ["x", "y"], 3)["recall"] == 1.0


def test_offline_scores_both_ways_without_a_model():
    out = offline()
    for way in ("keywords", "question"):
        r = out[way]
        assert r["n"] == len(load_gold())
        assert 0 <= r["recall@k"] <= r["hit@k"] <= 1 and 0 <= r["mrr"] <= 1
        assert all(len(row["retrieved"]) <= 3 for row in r["rows"])


def test_a_bad_query_scores_zero():
    gold = [{"id": "x", "question": "q", "keywords": "zzzz qqqq", "relevant": ["refunds"]}]
    assert offline(gold)["keywords"]["hit@k"] == 0.0


def test_live_scores_the_agents_own_keywords():
    gold = [{"id": "g1", "question": "When does my refund arrive?", "keywords": "", "relevant": ["refunds"]},
            {"id": "g2", "question": "Do you take PayPal?", "keywords": "", "relevant": ["payment-methods"]},
            {"id": "g3", "question": "hi", "keywords": "", "relevant": ["contact-support"]}]
    llm = FakeLLM([
        [use("search_help", query="refund card days")], [text("5 to 10 business days.")],
        [use("search_help", query="zzzz")], [use("search_help", 1, query="paypal")], [text("No.")],
        [text("Hello!")]])
    out = live(llm, "m", gold)
    assert out["agent_first"]["rows"][0]["queries"] == ["refund card days"]
    assert out["agent_first"]["rows"][0]["hit"] == 1.0
    assert out["agent_first"]["rows"][1]["hit"] == 0.0  # its first keywords missed
    assert out["agent_all"]["rows"][1]["hit"] == 1.0    # its second try found it
    assert out["no_search"] == 1 and out["agent_all"]["rows"][2]["hit"] == 0.0


def test_cli_offline(capsys):
    main([])
    assert "keywords" in capsys.readouterr().out


@pytest.mark.parametrize("k", [1, 5])
def test_other_k(k):
    assert offline(k=k)["keywords"]["n"] == len(load_gold())


def test_search_gate():
    """Release gate: a change that makes search worse on the gold set fails CI."""
    from subscription_agent.search_eval import gate_failures

    assert gate_failures(offline()) == []


def test_gate_catches_a_drop():
    from subscription_agent.search_eval import gate_failures

    bad = {"keywords": {"hit@k": 0.5, "recall@k": 0.95, "mrr": 0.95},
           "question": {"hit@k": 0.97, "recall@k": 0.9, "mrr": 0.9}}
    assert gate_failures(bad) == ["keywords hit@k 0.500 < 0.93"]
