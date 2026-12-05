"""Fail a pull request when a number in docs/scores.md gets worse.

Usage: python scripts/score_gate.py BASE_FILE HEAD_FILE

Reads the markdown table (Metric | Direction | Value | Source) from both files.
Fails (exit 1) when a metric present on base is missing on head, when its
direction changed, or when its value moved the wrong way. `n/a` on base never
fails; a number on base going to `n/a` on head fails.
"""

from __future__ import annotations

import sys
from pathlib import Path


def parse(text: str) -> dict[str, tuple[str, float | None]]:
    rows: dict[str, tuple[str, float | None]] = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[1] not in ("up", "down"):
            continue
        metric, direction, value = cells[0], cells[1], cells[2]
        num = None if value.lower() in ("n/a", "") else float(value.replace("$", "").replace(",", ""))
        rows[metric] = (direction, num)
    return rows


def compare(base: str, head: str) -> list[str]:
    b, h = parse(base), parse(head)
    problems = []
    for metric, (direction, old) in b.items():
        if metric not in h:
            problems.append(f"removed: {metric}")
            continue
        new_dir, new = h[metric]
        if new_dir != direction:
            problems.append(f"direction changed: {metric} ({direction} -> {new_dir})")
            continue
        if old is None:
            continue
        if new is None:
            problems.append(f"lost its number: {metric} (was {old})")
        elif (direction == "up" and new < old) or (direction == "down" and new > old):
            problems.append(f"got worse: {metric} ({old} -> {new})")
    return problems


def main(argv: list[str]) -> int:
    base, head = (Path(p).read_text() for p in argv[1:3])
    problems = compare(base, head)
    for p in problems:
        print(p)
    print("score gate: FAIL" if problems else "score gate: pass")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
