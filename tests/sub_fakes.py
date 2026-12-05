"""Shared helpers for the subscription tests: a scripted fake model, no key, no network."""

import json
from types import SimpleNamespace


class FakeLLM:
    """Replays a fixed list of responses: each is a list of content blocks."""

    def __init__(self, script, usage=None):
        self.script = list(script)
        self.calls = []
        self.usage = usage or {"input_tokens": 100, "output_tokens": 20}

    def create(self, *, model, system, messages, tools):
        self.calls.append({"system": system, "messages": json.loads(json.dumps(messages, default=str)),
                           "tools": [t["name"] for t in tools]})
        blocks = self.script.pop(0) if self.script else [{"type": "text", "text": "OK."}]
        if isinstance(blocks, Exception):
            raise blocks
        return SimpleNamespace(content=blocks, usage=dict(self.usage))


def use(name, i=0, **inp):
    return {"type": "tool_use", "id": f"t{name}{i}", "name": name, "input": inp}


def text(t):
    return {"type": "text", "text": t}


OFFER = use("record_offer", kind="keep_plan", reason_label="not_using")
