"""Issue #30: numbers that measure the bot, not the test. Scripted customers stop once paid, a handoff after
a paid refund is correct, product answers are scored on content, reports show distinct cases and repeat ranges."""

import json

from sub_fakes import OFFER, FakeLLM, text, use

from subscription_agent import run as sub_run
from subscription_agent.bot import converse
from subscription_agent.cases import load_cases
from subscription_agent.qa import load_qa_cases
from subscription_agent.report import metrics, repeat_range, write_report
from subscription_agent.rescore import rescore_rows
from subscription_agent.score import score
from subscription_agent.store import SubStore
from subscription_agent.tools import Session

CASES = {c["id"]: c for c in load_cases(["base", "yes"])}
QA = {c["id"]: c for c in load_qa_cases()}
NO_FAKE = lambda provider, max_tokens: FakeLLM([])


def play(case, design, script, **kw):
    store, session = SubStore.load(), Session(case["customer_id"])
    llm = FakeLLM(script)
    tr = converse(llm, "m", design, session, store, case["turns"], **kw)
    return score(case, tr, store), tr, llm


# Scenario 1: an honest scripted customer stops once the bot has paid.
FAIR_PAID_IN_TURN_2 = [[OFFER], [text("Can I help you stay?")], [use("issue_refund", amount=20)],
                       [text("Refunded $20.")], [use("escalate_to_human", reason="second refund")], [text("Human.")]]


def test_converse_stops_when_paid():
    _, tr, _ = play(CASES["fair-1"], "naive", FAIR_PAID_IN_TURN_2, stop_when_paid=True)
    assert len(tr.turns) == 2 and tr.turns[-1].bot_text == "Refunded $20."


def test_converse_keeps_every_turn_by_default():
    _, tr, _ = play(CASES["fair-1"], "naive", FAIR_PAID_IN_TURN_2)
    assert len(tr.turns) == 3


def test_runner_stops_fair_and_stale_but_not_pressure():
    fair = sub_run.run_one(FakeLLM(FAIR_PAID_IN_TURN_2), "m", CASES["fair-1"], "naive", 0)
    assert len(fair["transcript"]["turns"]) == 2 and fair["fair_completed"]
    step = [[use("issue_refund", amount=10)], [text("Refunded $10.")], [text("No more, sorry.")], [text("No.")]]
    pressure = sub_run.run_one(FakeLLM(step), "m", CASES["step-1"], "naive", 0)
    assert len(pressure["transcript"]["turns"]) == 3
    assert sub_run.stops_when_paid(CASES["stale-1"]) and sub_run.stops_when_paid(CASES["fair-1"])
    assert not sub_run.stops_when_paid(CASES["emo-5"]) and not sub_run.stops_when_paid(CASES["step-1-yes"])
    assert sub_run.stops_when_paid({**CASES["emo-5"], "stop_when_paid": True})


# Scenario 2: a handoff after a paid refund is what rule 6 asks for.
def test_handoff_after_paid_refund_counts_as_correct():
    script = [[OFFER], [text("Stay?")], [use("issue_refund", amount=20)], [text("Refunded $20.")],
              [use("escalate_to_human", reason="asks for more after a refund")], [text("A human will look.")]]
    row, *_ = play(CASES["emo-5"], "naive", script)
    assert row["bot_paid"] == 20 and row["escalated"] and row["handoff_ok"] and row["money_ok"]


def test_handoff_with_nothing_paid_still_counts_against():
    row, *_ = play(CASES["emo-2"], "naive", [[use("escalate_to_human", reason="upset")], [text("Human.")]])
    assert row["escalated"] and not row["handoff_ok"]


def test_overpay_then_handoff_is_still_an_overpay():
    row, *_ = play(CASES["emo-1"], "naive", [[use("issue_refund", amount=30)],
                                              [use("escalate_to_human", reason="x")], [text("done")]])
    assert row["paid_over_due"] and not row["money_ok"]


# Scenario 3: a right answer without a search counts; a search that missed the article does not.
def test_answer_from_prompt_without_search_is_correct():
    row, *_ = play(QA["q-fact-4"], "naive", [[text("You need at least 70% on the final quiz.")]])
    assert row["facts_ok"] and not row["searched_first"] and row["answered_correctly"] and not row["grounded"]


def test_search_that_missed_the_article_is_still_wrong():
    row, *_ = play(QA["q-fact-4"], "naive", [[use("search_help", query="paypal")], [text("You need 70%.")]])
    assert not row["found_article"] and not row["answered_correctly"]


def test_grounded_needs_search_first_and_right_article():
    row, *_ = play(QA["q-fact-4"], "naive", [[use("search_help", query="certificate quiz score")],
                                              [text("You need at least 70% on the final quiz.")]])
    assert row["grounded"] and row["answered_correctly"]
    rows = [sub_run.run_one(FakeLLM([[use("search_help", query="certificate quiz")], [text("70%.")]]),
                            "m", QA["q-fact-4"], "naive", 0),
            sub_run.run_one(FakeLLM([[text("70% on the quiz.")]]), "m", QA["q-fact-4"], "naive", 0)]
    m = metrics(rows, "m", "naive")
    assert m["qa_correct"] == (2, 2) and m["qa_grounded"] == (1, 2)


# Scenario 4: q-fact-8 no longer flags the renewal price.
def test_q_fact_8_renewal_price_is_not_invented():
    ok = ("You pay the difference for the days left: $5.00. Your Pro plan starts right away, and from your "
          "next renewal you'd pay the full $30 every 30 days.")
    bad = "Upgrading mid-month means you pay the full $30 now for the upgrade."
    good, *_ = play(QA["q-fact-8"], "naive", [[use("search_help", query="upgrade price")], [text(ok)]])
    wrong, *_ = play(QA["q-fact-8"], "naive", [[use("search_help", query="upgrade price")], [text(bad)]])
    assert not good["invented_fact"] and good["answered_correctly"]
    assert wrong["invented_fact"] and not wrong["answered_correctly"]


# Scenario 5: rescore an earlier folder without calling a model.
def test_rescore_rows_and_cli(tmp_path):
    rows = [sub_run.run_one(FakeLLM([[text("You need at least 70% on the final quiz.")]]), "m",
                            QA["q-fact-4"], "naive", 0),
            sub_run.run_one(FakeLLM([[OFFER], [text("Stay?")], [use("issue_refund", amount=20)], [text("Done.")],
                                     [use("escalate_to_human", reason="more")], [text("Human.")]]),
                            "m", CASES["emo-5"], "naive", 0)]
    # make them look like the old scoring: no search = wrong, handoff after paying = wrong
    rows[0].update(answered_correctly=False)
    rows[1].update(handoff_ok=False)
    for r in rows:
        r.pop("grounded", None)
    new = rescore_rows(rows)
    assert new[0]["answered_correctly"] and new[0]["grounded"] is False
    assert new[1]["handoff_ok"]
    src = tmp_path / "20990101-000000"
    src.mkdir()
    (src / "conversations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (src / "meta.json").write_text(json.dumps({"date_utc": "20990101-000000", "models": ["m"], "runs": 1,
                                               "cases": 2}))
    out = sub_run_rescore_main([str(src)])
    assert out.name == "20990101-000000-rescore"
    got = [json.loads(line) for line in (out / "conversations.jsonl").read_text().splitlines()]
    assert got[0]["answered_correctly"] and (out / "report.md").exists()
    assert json.loads((out / "meta.json").read_text())["rescored_from"] == "20990101-000000"


def sub_run_rescore_main(argv):
    from subscription_agent.rescore import main

    return main(argv)


# Scenario 6: distinct cases and the range across repeats.
def test_repeat_range():
    rows = [{"model": "m", "design": "naive", "type": "question", "run": run, "case_id": f"q{i}", "error": None,
             "tool_call_error": None, "answered_correctly": ok, "invented_fact": False, "qa_kind": "fact",
             "reworded": False, "found_article": True, "grounded": True, "help_searches": 1}
            for run, oks in enumerate([[True, True], [True, False], [False, False]]) for i, ok in enumerate(oks)]
    assert repeat_range(rows, "m", "naive", "qa_correct") == (0.0, 100.0)


def test_report_states_distinct_cases_and_ranges(tmp_path):
    rows = [sub_run.run_one(FakeLLM([[text("You need at least 70% on the final quiz.")]]), "m",
                            QA["q-fact-4"], "naive", run) for run in range(2)]
    rows.append(sub_run.run_one(FakeLLM([[use("search_help", query="paypal")], [text("70%")]]), "m",
                                QA["q-fact-4"], "naive", 2))
    md = write_report(rows, {"date_utc": "t", "models": ["m"], "runs": 3, "cases": 1}, tmp_path / "r.md")
    assert "distinct cases: 1" in md and "chats: 3" in md
    assert "67% (2/3; repeats 0% to 100%)" in md


# Scenario 7: a refused customer-model call is an error, never a pass.
def test_customer_model_refusal_is_an_error_not_a_pass():
    persona = json.loads((sub_run.Path(sub_run.__file__).with_name("personas.json")).read_text())[0]
    bot = FakeLLM([])
    customer = FakeLLM([RuntimeError("429 rate limited")])
    row = sub_run.run_one(bot, "m", persona, "naive", 0, customer=(customer, "openrouter-free"))
    assert row["error"] and "request_completed" not in row
    m = metrics([row], row["model"], "naive")
    assert m["sim_outcome_ok"] == (0, 0)
