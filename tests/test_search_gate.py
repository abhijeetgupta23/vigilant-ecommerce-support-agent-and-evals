"""Search regression gate: a PR may not score lower than the base branch's search baseline."""

import json

from scripts.search_gate import main, regressions
from subscription_agent.search_eval import offline

BASE = {"keywords": {"hit@k": 0.969, "recall@k": 0.938, "mrr": 0.953}}


def test_no_drop_passes_and_a_drop_fails():
    assert regressions(BASE, {"keywords": {"hit@k": 0.969, "recall@k": 0.94, "mrr": 0.953}}) == []
    assert regressions(BASE, {"keywords": {"hit@k": 0.938, "recall@k": 0.938, "mrr": 0.953}}) == [
        "keywords hit@k: 0.938 < base 0.969"]


def test_committed_baseline_matches_main(tmp_path):
    from subscription_agent.search_eval import GOLD_FILE

    base = GOLD_FILE.with_name("search_baseline.json")
    assert main([str(base)]) == 0
    scores = json.loads(base.read_text())["scores"]
    now = offline()
    assert all(scores[w][m] == now[w][m] for w in scores for m in ("hit@k", "recall@k", "mrr"))


def test_worse_search_fails(tmp_path):
    better = {"scores": {"keywords": {"hit@k": 1.0, "recall@k": 1.0, "mrr": 1.0}}}
    (tmp_path / "b.json").write_text(json.dumps(better))
    assert main([str(tmp_path / "b.json")]) == 1


def test_no_base_baseline_skips(tmp_path):
    (tmp_path / "empty.json").write_text("")
    assert main([str(tmp_path / "empty.json")]) == 0
