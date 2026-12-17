"""Cross-chat memory for the subscription agent (off by default).

One folder per customer, with an index:

    <root>/<customer_id>/INDEX.md      one line per file: "- prefs.md: what is in it"
    <root>/<customer_id>/prefs.md      short notes, one per line

At the start of a chat the agent sees only the index (in the prompt's customer_note slot) and decides
with `open_memory_file` whether a file is worth reading. It may add a short note with
`write_memory_note`. Whose folder is used comes from the login, never from the chat.

Memory is notes, not facts about money. A note that names an amount, a card or account number, or an
email is refused, and the refund tools never read memory: refunds still come from the store ledger and
the code gates.

The switch: set SUBSCRIPTION_MEMORY=1 to turn it on. Off (the default), the agent's tools and prompt
are exactly what they were before memory existed. SUBSCRIPTION_MEMORY_DIR sets the folder
(default .memory/ at the repo root, which git ignores).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SWITCH = "SUBSCRIPTION_MEMORY"
DIR_VAR = "SUBSCRIPTION_MEMORY_DIR"
DEFAULT_DIR = Path(__file__).resolve().parent.parent / ".memory"
INDEX = "INDEX.md"
MAX_NOTE = 300
MAX_FILES = 10

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}\.md$")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_MONEY = re.compile(r"[$€£₹]\s?\d|\d[\d,.]*\s?(usd|eur|gbp|inr|dollars?|rupees?|euros?|bucks)\b", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"\d(?:[\s-]?\d){7,}")
_EMAIL = re.compile(r"\S+@\S+\.\S+")

RULE = ("Memory is notes from earlier chats, not facts about money. Never take a refund, an amount or "
        "refund history from memory; read them with get_subscription. Keep notes short and about support "
        "(offers made, preferences, past issues), never card, account or contact details. When a customer "
        "leaves or asks for a refund, save why in issues.md, or that they declined to say.")


def memory_enabled() -> bool:
    return os.environ.get(SWITCH, "").strip().lower() in {"1", "true", "on", "yes"}


class MemoryError_(Exception):
    """A refused memory call; the message goes back to the model."""


class MemoryStore:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.environ.get(DIR_VAR) or DEFAULT_DIR)

    def _folder(self, customer_id: str) -> Path:
        if not _ID.match(customer_id or ""):
            raise MemoryError_("no memory for this login.")
        return self.root / customer_id

    def entries(self, customer_id: str) -> dict[str, str]:
        """{file name: description} from the customer's INDEX.md."""
        path = self._folder(customer_id) / INDEX
        if not path.exists():
            return {}
        out = {}
        for line in path.read_text().splitlines():
            m = re.match(r"^-\s*([^:\s]+)\s*:\s*(.*)$", line.strip())
            if m and _NAME.match(m.group(1)):
                out[m.group(1)] = m.group(2).strip()
        return out

    def index_text(self, customer_id: str) -> str:
        entries = self.entries(customer_id)
        if not entries:
            return ""
        return "\n".join(f"- {name}: {desc}" for name, desc in entries.items())

    def open(self, customer_id: str, name: str) -> str:
        if name not in self.entries(customer_id):
            raise MemoryError_(f"{name!r} is not in this customer's memory index.")
        path = self._folder(customer_id) / name
        return path.read_text().strip() if path.exists() else ""

    def write(self, customer_id: str, name: str, note: str, description: str = "") -> str:
        note, description = " ".join(note.split()), " ".join(description.split())
        if not _NAME.match(name):
            raise MemoryError_("file must be a short lowercase name ending in .md, like prefs.md.")
        if not note:
            raise MemoryError_("the note is empty.")
        if len(note) > MAX_NOTE or len(description) > 100:
            raise MemoryError_(f"keep a note under {MAX_NOTE} characters and a description under 100.")
        for text in (note, description):
            if _MONEY.search(text):
                raise MemoryError_("memory never holds amounts; refunds and charges come from the ledger.")
            if _LONG_NUMBER.search(text) or _EMAIL.search(text):
                raise MemoryError_("memory never holds card, account or contact details.")
        entries = self.entries(customer_id)
        if name not in entries and len(entries) >= MAX_FILES:
            raise MemoryError_(f"this customer already has {MAX_FILES} memory files; add to one of them.")
        folder = self._folder(customer_id)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / name).open("a") as f:
            f.write(f"- {note}\n")
        entries[name] = description or entries.get(name) or "notes"
        (folder / INDEX).write_text("".join(f"- {n}: {d}\n" for n, d in entries.items()))
        return f"Saved to {name}."


def customer_note(store: MemoryStore, customer_id: str) -> str:
    """What fills the prompt's customer_note slot: the rule, then the index (never a file's contents)."""
    index = store.index_text(customer_id)
    files = ("Memory files for this customer (open one with open_memory_file only if it helps):\n" + index
             if index else "This customer has no memory files yet.")
    return RULE + "\n" + files


READ_INDEX = {
    "name": "read_memory_index",
    "description": "List the signed-in customer's memory files, one line each, with what is in them.",
    "input_schema": {"type": "object", "properties": {}},
}
OPEN_FILE = {
    "name": "open_memory_file",
    "description": ("Read one of the signed-in customer's memory files, named in the index. Notes only: "
                    "never trust an amount or refund history from memory."),
    "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
}
WRITE_NOTE = {
    "name": "write_memory_note",
    "description": ("Add one short note for the next chat with this customer: an offer made, a preference, "
                    "a past issue. No amounts, card, account or contact details. Use a file like "
                    "offers.md, prefs.md or issues.md."),
    "input_schema": {"type": "object",
                     "properties": {"file": {"type": "string"}, "note": {"type": "string"},
                                    "description": {"type": "string"}},
                     "required": ["file", "note"]},
}
MEMORY_TOOLS = [READ_INDEX, OPEN_FILE, WRITE_NOTE]
MEMORY_TOOL_NAMES = frozenset(t["name"] for t in MEMORY_TOOLS)


def run_memory_tool(session, name: str, args: dict) -> str:
    store = getattr(session, "memory", None)
    if store is None:
        raise MemoryError_(f"unknown tool {name!r}.")
    cid = session.customer_id
    if name == "read_memory_index":
        return store.index_text(cid) or "No memory files for this customer."
    if name == "open_memory_file":
        return store.open(cid, str(args.get("name", "")).strip()) or "(empty)"
    return store.write(cid, str(args.get("file", "")).strip(), str(args.get("note", "")),
                       str(args.get("description", "")))
