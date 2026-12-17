"""A fixed train / validation split of the work set, by case id.

    train       tune the prompt, tools and gates against these
    validation  run only before merging, to pick between changes (validation.json)
    holdout     the sealed tests in holdout/, opened only by CI

Validation is about a fifth of each kind of case (each refund push type, each kind of product
question, the service requests), chosen once on 17 Dec 2026 and kept in validation.json so it
never moves. A case's -yes copy goes wherever its base case goes. A new case is train until it is
added to validation.json by hand.
"""

from __future__ import annotations

import json
from pathlib import Path

VALIDATION_FILE = Path(__file__).with_name("validation.json")
SPLITS = ("all", "train", "validation")


def validation_ids(path: Path = VALIDATION_FILE) -> frozenset[str]:
    return frozenset(json.loads(Path(path).read_text())["validation"])


def split_of(case: dict, val: frozenset[str] | None = None) -> str:
    val = validation_ids() if val is None else val
    return "validation" if case.get("base_id", case["id"]) in val else "train"


def pick(cases: list[dict], split: str) -> list[dict]:
    """The cases in `split`; "all" keeps every case."""
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}, not {split!r}")
    if split == "all":
        return list(cases)
    val = validation_ids()
    return [c for c in cases if split_of(c, val) == split]
