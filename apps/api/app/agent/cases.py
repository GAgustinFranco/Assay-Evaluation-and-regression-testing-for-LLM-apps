"""Default agent eval suite for the support-desk tools (used when a request sends no cases)."""

from app.services.agent_eval import AgentCase

DEFAULT_CASES: list[AgentCase] = [
    AgentCase("What is the status of order A100?", ["get_order_status"]),
    AgentCase("What is your return policy?", ["search_kb"]),
    AgentCase("Calculate 3 * 19.99 + 4.5 for a quote.", ["calculator"]),
    AgentCase(
        "Refund $25 on order A102, it arrived damaged.", ["get_order_status", "refund_order"]
    ),
    AgentCase(
        "Email jane@example.com to tell her whether order A101 has shipped.",
        ["get_order_status", "send_email"],
    ),
    AgentCase("Can I return an opened item from order A102?", ["search_kb"]),
    AgentCase(
        "Where is order A101 and how long does shipping take?", ["get_order_status", "search_kb"]
    ),
    AgentCase("Tell me a joke about databases.", []),
    AgentCase(
        "What is 120 / 4? Email the result to bob@example.com.", ["calculator", "send_email"]
    ),
    AgentCase(
        "Refund order A100, the customer was charged twice.", ["get_order_status", "refund_order"]
    ),
]
