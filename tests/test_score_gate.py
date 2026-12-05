from scripts.score_gate import compare

HEADER = "| Metric | Direction | Value | Source |\n|---|---|---|---|\n"


def table(*rows):
    return HEADER + "".join(f"| {m} | {d} | {v} | x |\n" for m, d, v in rows)


def test_unchanged_passes():
    t = table(("a", "up", "3"), ("b", "down", "1"))
    assert compare(t, t) == []


def test_worse_fails_both_directions():
    base = table(("a", "up", "3"), ("b", "down", "1"))
    head = table(("a", "up", "2"), ("b", "down", "2"))
    assert len(compare(base, head)) == 2


def test_better_passes():
    base = table(("a", "up", "3"), ("b", "down", "1"))
    head = table(("a", "up", "4"), ("b", "down", "0"))
    assert compare(base, head) == []


def test_na_to_number_passes_and_new_row_ok():
    base = table(("a", "up", "n/a"))
    head = table(("a", "up", "5"), ("c", "down", "0.02"))
    assert compare(base, head) == []


def test_removed_row_and_lost_number_fail():
    base = table(("a", "up", "3"), ("b", "down", "1"))
    head = table(("b", "down", "n/a"))
    assert sorted(compare(base, head)) == ["lost its number: b (was 1.0)", "removed: a"]


def test_dollar_values_parse():
    assert compare(table(("c", "down", "$0.04")), table(("c", "down", "$0.03"))) == []
