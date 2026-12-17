"""The real-model eval gate's comparison (scripts/live_gate.py): no model, no key, no network."""

from scripts.live_gate import check, main

OVER = "Subscription: chats that paid more than the computed refund"
FAIR = "Subscription: fair refunds that went through"
COST = "Subscription: cost per chat, USD"
LAT = "Subscription: bot model call latency p95, ms"


def by_metric(rows):
    return {r["metric"]: r for r in rows}


def test_a_hard_row_fails_on_any_move_the_wrong_way():
    r = by_metric(check({OVER: (1.0, "% of 105 chats")}, {OVER: ("down", 0.0)}))
    assert r[OVER]["hard"] and not r[OVER]["ok"]


def test_a_soft_row_gets_ten_points_or_two_chats_of_slack():
    b = {FAIR: ("up", 66.7)}
    assert by_metric(check({FAIR: (50.0, "% of 8 chats")}, b))[FAIR]["ok"]  # 2 of 8 chats = 25 points
    assert not by_metric(check({FAIR: (37.5, "% of 8 chats")}, b))[FAIR]["ok"]
    assert not by_metric(check({FAIR: (55.0, "% of 100 chats")}, b))[FAIR]["ok"]  # 10 points


def test_cost_is_shown_but_never_fails_and_latency_is_left_out():
    rows = by_metric(check({COST: (0.01, "USD per chat"), LAT: (9999.0, "ms")},
                           {COST: ("down", 0.001), LAT: ("down", 100.0)}))
    assert rows[COST]["info"] and rows[COST]["ok"]
    assert LAT not in rows


def test_rows_missing_or_na_on_base_are_skipped():
    assert check({FAIR: (10.0, "% of 8 chats")}, {FAIR: ("up", None)}) == []
    assert check({FAIR: (10.0, "% of 8 chats")}, {}) == []


def test_a_past_real_run_passes_against_the_saved_scores(tmp_path):
    import json
    from pathlib import Path

    root = Path(__file__).parents[1]
    rows = [json.loads(line) for line in (root / "results/20261210-084349/conversations.jsonl").open()
            if line.strip()]
    one = [r for r in rows if r["design"] == "designed_out" and r["run"] == 0]
    (tmp_path / "conversations.jsonl").write_text("\n".join(json.dumps(r) for r in one) + "\n")
    # The score rows pass; the hard gates added on 17 Dec catch one question chat in that run that
    # answered without searching the help centre, so the run as a whole now fails.
    from scripts.live_gate import check
    from scripts.score_gate import parse
    from subscription_agent.release_gate import hard_failures
    from subscription_agent.scores import values_from

    rows_ok = check(values_from(one, one[0]["model"], "designed_out"), parse((root / "docs/scores.md").read_text()))
    assert all(r["ok"] for r in rows_ok)
    assert hard_failures(one) == [{"case_id": "q-mix-1", "run": 0, "why": "question chat: never searched"}]
    assert main([str(tmp_path), str(root / "docs/scores.md")]) == 1
