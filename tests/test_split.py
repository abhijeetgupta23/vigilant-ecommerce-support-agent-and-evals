"""The fixed train / validation split of the work set (split.py, validation.json)."""

import json
from collections import Counter

import pytest
from sub_fakes import FakeLLM

from subscription_agent import run as sub_run
from subscription_agent.run import SCRIPTS, suite_cases
from subscription_agent.split import pick, split_of, validation_ids

CASES = suite_cases("all", list(SCRIPTS))
BASES = {c.get("base_id", c["id"]) for c in CASES}


def _family(case):
    return case["id"].rsplit("-", 1)[0] if case["type"] == "question" else case["type"]


def test_validation_ids_are_real_cases():
    assert validation_ids() <= BASES


def test_train_and_validation_cover_the_work_set_once():
    train, val = pick(CASES, "train"), pick(CASES, "validation")
    assert len(train) + len(val) == len(CASES) == len(pick(CASES, "all"))
    assert not {c["id"] for c in train} & {c["id"] for c in val}


def test_yes_copies_follow_their_base_case():
    for c in CASES:
        if "base_id" in c and c["base_id"] != c["id"]:
            assert split_of(c) == split_of({"id": c["base_id"]})


def test_every_kind_of_case_is_in_both_splits():
    base = {}
    for c in CASES:
        base.setdefault(c.get("base_id", c["id"]), c)
    fams = Counter(_family(c) for c in base.values())
    val = Counter(_family(base[i]) for i in validation_ids())
    for fam, n in fams.items():
        assert 1 <= val[fam] < n, fam
        assert val[fam] <= max(1, round(n * 0.2)), fam


def test_unknown_split_is_refused():
    with pytest.raises(ValueError):
        pick(CASES, "test")


def test_runner_takes_a_split(tmp_path):
    out = sub_run.main(["--models", "anthropic:fake", "--runs", "1", "--suite", "qa", "--split", "validation",
                        "--out", str(tmp_path)], make_llm=lambda provider, max_tokens: FakeLLM([]))
    rows = [json.loads(line) for line in (out / "conversations.jsonl").read_text().splitlines()]
    want = {c["id"] for c in pick(suite_cases("qa", list(SCRIPTS)), "validation")}
    assert {r["case_id"] for r in rows} == want
    assert json.loads((out / "meta.json").read_text())["split"] == "validation"
