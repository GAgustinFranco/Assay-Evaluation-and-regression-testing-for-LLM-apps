"""The agent's tools: a tiny, deterministic support-desk sandbox.

Every tool is simulated (static data, no network, no real side effects), so evals are offline
and repeatable. `sensitive=True` marks actions with real-world consequences in a real product
(refunds, emails): the agent graph pauses for human approval before running them.
"""

import ast
import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    args: dict[str, str]  # argument name -> short description
    sensitive: bool
    run: Callable[[Mapping[str, Any]], str]


ORDERS: dict[str, dict[str, Any]] = {
    "A100": {"status": "shipped", "carrier": "UPS", "total": 59.97},
    "A101": {"status": "processing", "carrier": None, "total": 19.99},
    "A102": {"status": "delivered", "carrier": "DHL", "total": 25.00},
}

ARTICLES = [
    "Return policy: items can be returned within 30 days of delivery; opened items get store "
    "credit instead of a refund.",
    "Shipping: standard shipping takes 3-5 business days, express shipping takes 1-2.",
    "Refunds: approved refunds go back to the original payment method within 5 business days.",
]


def _text(args: Mapping[str, Any], name: str) -> str:
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _order(args: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    order_id = _text(args, "order_id").upper()
    if order_id not in ORDERS:
        raise ValueError(f"order {order_id} not found")
    return order_id, ORDERS[order_id]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3}


def search_kb(args: Mapping[str, Any]) -> str:
    query = _words(_text(args, "query"))
    best = max(ARTICLES, key=lambda article: len(query & _words(article)))
    return best if query & _words(best) else "No matching article."


def get_order_status(args: Mapping[str, Any]) -> str:
    order_id, order = _order(args)
    carrier = f" via {order['carrier']}" if order["carrier"] else ""
    return f"Order {order_id} is {order['status']}{carrier}; total ${order['total']:.2f}."


# Safe arithmetic: walk the parsed expression and allow only numbers and these operators
# (never eval(): it would run arbitrary code chosen by the model).
_OPERATORS: dict[type[ast.AST], Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
}


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.operand))
    raise ValueError("only numbers and + - * / are allowed")


def calculator(args: Mapping[str, Any]) -> str:
    expression = _text(args, "expression")
    try:
        result = _evaluate(ast.parse(expression, mode="eval").body)
    except (SyntaxError, ZeroDivisionError) as exc:
        raise ValueError(f"cannot evaluate {expression!r}") from exc
    return f"{expression} = {round(result, 4):g}"


def refund_order(args: Mapping[str, Any]) -> str:
    order_id, order = _order(args)
    amount = args.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, int | float):
        raise ValueError("amount is required")
    if not 0 < amount <= order["total"]:
        raise ValueError(f"amount must be between 0 and the order total ${order['total']:.2f}")
    return f"Refund of ${amount:.2f} issued for order {order_id} (simulated)."


def send_email(args: Mapping[str, Any]) -> str:
    to = _text(args, "to")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", to):
        raise ValueError(f"invalid email address {to!r}")
    return f"Email to {to} sent with subject {_text(args, 'subject')!r} (simulated)."


DEFAULT_TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool("search_kb", "Search help-center articles.", {"query": "search text"}, False,
             search_kb),
        Tool("get_order_status", "Look up an order's status and total.",
             {"order_id": "e.g. A100"}, False, get_order_status),
        Tool("calculator", "Evaluate arithmetic with + - * /.",
             {"expression": "e.g. 3 * 19.99"}, False, calculator),
        Tool("refund_order", "Refund part or all of an order.",
             {"order_id": "e.g. A100", "amount": "number, in dollars"}, True, refund_order),
        Tool("send_email", "Send an email to a customer.",
             {"to": "email address", "subject": "text", "body": "text"}, True, send_email),
    )
}  # fmt: skip


def run_tool(tool: Tool, args: Mapping[str, Any]) -> str:
    """Runs a tool; bad arguments become an `error: ...` observation the agent can react to."""
    try:
        return tool.run(args)
    except ValueError as exc:
        return f"error: {exc}"
