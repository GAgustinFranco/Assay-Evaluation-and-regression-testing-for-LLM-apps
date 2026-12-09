"""A deterministic, offline "model" for the agent: keyword rules instead of an LLM.

`FakeProvider` echoes text, which is never a valid tool decision, so the offline demo and tests
use this provider instead. It implements the same `Provider` protocol and reads the prompt
built by `graph.plan_prompt` (the `Task:` line and the `Observation:` lines). Its rules are
intentionally naive (e.g. it never checks an order before emailing about it), so the default
suite shows an imperfect tool-choice accuracy, like a real small model would.
"""

import json
import re
from collections.abc import AsyncIterator, Sequence
from typing import Any

from app.agent.graph import REJECTED_OBSERVATION
from app.providers.base import (
    Embeddings,
    Generation,
    StreamEvent,
    UnsupportedOperationError,
    estimate_tokens,
)

ORDER_RE = re.compile(r"\b([A-Z]\d{3})\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}")
AMOUNT_RE = re.compile(r"\$(\d+(?:\.\d+)?)")
EXPRESSION_RE = re.compile(r"\d+(?:\.\d+)?(?:\s*[-+*/]\s*\d+(?:\.\d+)?)+")


def plan_calls(task: str) -> list[tuple[str, dict[str, Any]]]:
    """The tool calls these rules would make for `task`, in order."""
    lower = task.lower()
    order = ORDER_RE.search(task)
    calls: list[tuple[str, dict[str, Any]]] = []
    if order and any(word in lower for word in ("status", "where", "refund")):
        calls.append(("get_order_status", {"order_id": order.group(1)}))
    if any(phrase in lower for phrase in ("policy", "how long", "can i")):
        calls.append(("search_kb", {"query": task}))
    if expression := EXPRESSION_RE.search(task):
        calls.append(("calculator", {"expression": expression.group(0)}))
    if order and "refund" in lower:
        args: dict[str, Any] = {"order_id": order.group(1)}
        if amount := AMOUNT_RE.search(task):
            args["amount"] = float(amount.group(1))
        calls.append(("refund_order", args))
    if (email := EMAIL_RE.search(task)) and any(w in lower for w in ("email", "notify", "send")):
        args = {"to": email.group(0), "subject": "Your request", "body": " ".join(task.split())}
        calls.append(("send_email", args))
    return calls


def decide(prompt: str) -> str:
    task = next((line[6:] for line in prompt.splitlines() if line.startswith("Task: ")), "")
    observations = [line[13:] for line in prompt.splitlines() if line.startswith("Observation: ")]
    calls = plan_calls(task)
    if observations and observations[-1] == REJECTED_OBSERVATION:
        return json.dumps({"answer": "I did not complete the action: a reviewer rejected it."})
    if len(observations) < len(calls):
        tool, args = calls[len(observations)]
        return json.dumps({"tool": tool, "args": args})
    if not calls:
        return json.dumps({"answer": "I cannot help with that using my tools."})
    return json.dumps({"answer": f"Done. {observations[-1]}"})


class KeywordPlannerProvider:
    name = "fake"

    def __init__(self, *, model: str = "fake-agent") -> None:
        self.model = model

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        text = decide(prompt)
        input_tokens = estimate_tokens((system or "") + prompt)
        output_tokens = estimate_tokens(text)
        return Generation(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=float(input_tokens + output_tokens),
            cost_usd=0.0,
        )

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        generation = await self.generate(prompt, system=system)
        yield generation.text
        yield generation

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        raise UnsupportedOperationError(self.name, "the keyword planner has no embeddings")

    async def aclose(self) -> None:
        return None
