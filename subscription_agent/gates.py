"""Refund tools and their gates. Filled in by issue #9."""

REFUND_TOOL_NAMES: frozenset = frozenset()


def refund_tools(design: str) -> list[dict]:
    return []


def run_refund_tool(session, store, name, args) -> str:
    raise NotImplementedError
