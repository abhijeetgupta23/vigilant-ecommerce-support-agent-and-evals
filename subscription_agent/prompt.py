"""The system prompt. Every design gets the same one. Built out into named layers by issue #10."""

SYSTEM_PROMPT = "You are the customer support assistant for a monthly course subscription."


def build_prompt(customer_note: str = "") -> str:
    return SYSTEM_PROMPT
