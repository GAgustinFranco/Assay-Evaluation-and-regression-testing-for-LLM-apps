"""Adapts the LangGraph agent to the eval engine's `AgentTarget` protocol.

An offline eval has nobody to click "approve": the approval policy answers every interrupt the
same way, and the number of interrupts is reported (it proves sensitive calls were gated).
"""

import uuid

from app.agent.graph import DEFAULT_MAX_STEPS, AgentGraph, AgentOutcome
from app.agent.tools import Tool
from app.providers.base import Provider
from app.services.agent_eval import AgentEndStatus, AgentTrace, ApprovalPolicy, ToolCall


def to_trace(outcome: AgentOutcome, approvals_requested: int) -> AgentTrace:
    return AgentTrace(
        status=_end_status(outcome),
        answer=outcome.answer,
        tool_calls=[
            ToolCall(
                tool=item["tool"],
                args=item["args"],
                sensitive=item["sensitive"],
                approved=item["approved"],
                observation=item["observation"],
            )
            for item in outcome.history
        ],
        steps=outcome.steps,
        approvals_requested=approvals_requested,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
        cost_usd=outcome.cost_usd,
        error=outcome.error,
    )


def _end_status(outcome: AgentOutcome) -> AgentEndStatus:
    if outcome.status == "completed":
        return "completed"
    if outcome.status == "max_steps":
        return "max_steps"
    return "failed"


class GraphAgentTarget:
    def __init__(
        self,
        provider: Provider,
        *,
        tools: dict[str, Tool] | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
    ) -> None:
        self.provider = provider
        self.tools = tools
        self.max_steps = max_steps

    async def run(self, task: str, *, approval: ApprovalPolicy) -> AgentTrace:
        graph = AgentGraph(self.provider, tools=self.tools)  # fresh in-memory checkpointer
        thread_id = uuid.uuid4().hex
        outcome = await graph.start(task, thread_id=thread_id, max_steps=self.max_steps)
        approvals = 0
        while outcome.status == "awaiting_approval":
            approvals += 1
            outcome = await graph.resume(thread_id, approved=approval == "approve")
        return to_trace(outcome, approvals)
