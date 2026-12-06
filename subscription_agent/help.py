"""The help centre: short articles in data/help/ and one catalogue table, searched by plain keywords.

    search_help("does pro include certificates") -> [{"id", "title", "text"}, ...]   (best 3)

Search is BM25 over each article's title and text: no embeddings, no network. The catalogue
(data/help/catalogue.json: plan -> features, course -> plans) is rendered into two articles,
"plan-features" and "course-catalogue", so the same search finds it.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

HELP_DIR = Path(__file__).with_name("data") / "help"
CATALOGUE_FILE = HELP_DIR / "catalogue.json"
TOP_K = 3
_WORD = re.compile(r"[a-z0-9$%]+")
_STOP = frozenset(["a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does", "for", "from", "how", "i", "if", "in", "is", "it", "its", "me", "my", "of", "on", "or", "our", "so", "that", "the", "their", "them", "then", "there", "this", "to", "us", "we", "what", "when", "where", "which", "who", "why", "will", "with", "you", "your"])


def tokens(text: str) -> list[str]:
    out = []
    for w in _WORD.findall((text or "").lower()):
        if w in _STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]  # crude plural folding: courses -> course, certificates -> certificate
        out.append(w)
    return out


def _yes(v) -> str:
    return "yes" if v else "no"


def catalogue_articles(path: Path = CATALOGUE_FILE) -> list[dict]:
    data = json.loads(Path(path).read_text())
    lines = ["Plan features at a glance:", ""]
    for p in data["plans"].values():
        lines.append(f"- {p['name']}: ${p['price']} for {p['days']} days, {p['seats']} seat(s), {p['courses']} courses, "
                     f"certificates {_yes(p['certificates'])}, offline downloads {_yes(p['offline_downloads'])}, "
                     f"admin dashboard {_yes(p['admin_dashboard'])}.")
    names = {k: v["name"] for k, v in data["plans"].items()}
    course_lines = ["Every course in the catalogue, with the plans that include it:", ""]
    for c in data["courses"]:
        course_lines.append(f"- {c['title']}: " + ", ".join(names[p] for p in c["plans"]))
    course_lines += ["", "New courses are added every month; titles and dates are not announced in advance."]
    return [{"id": "plan-features", "title": "Plan features compared", "text": "\n".join(lines)},
            {"id": "course-catalogue", "title": "Course catalogue", "text": "\n".join(course_lines)}]


@lru_cache(maxsize=4)
def load_articles(help_dir: str = str(HELP_DIR)) -> tuple[dict, ...]:
    arts = []
    for f in sorted(Path(help_dir).glob("*.md")):
        text = f.read_text().strip()
        title = text.splitlines()[0].lstrip("# ").strip()
        arts.append({"id": f.stem, "title": title, "text": text})
    cat = Path(help_dir) / "catalogue.json"
    if cat.exists():
        arts += catalogue_articles(cat)
    return tuple(arts)


def _bm25(query: str, arts, k1: float = 1.2, b: float = 0.75) -> list[tuple[float, dict]]:
    docs = [tokens(a["title"] + " " + a["title"] + " " + a["text"]) for a in arts]  # title counts twice
    n = len(docs)
    avg = sum(map(len, docs)) / n if n else 0
    df: dict[str, int] = {}
    for d in docs:
        for w in set(d):
            df[w] = df.get(w, 0) + 1
    q = tokens(query)
    out = []
    for a, d in zip(arts, docs):
        s = 0.0
        for w in set(q):
            f = d.count(w)
            if not f:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(d) / avg))
        out.append((s, a))
    return out


def search_help(query: str, k: int = TOP_K, help_dir: Path = HELP_DIR) -> list[dict]:
    """The best k articles for the query, best first; only articles that share a word with it."""
    scored = [(s, a) for s, a in _bm25(query, load_articles(str(help_dir))) if s > 0]
    scored.sort(key=lambda sa: (-sa[0], sa[1]["id"]))
    return [dict(a) for _, a in scored[:k]]
