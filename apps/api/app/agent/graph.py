"""Tool-using agent as a LangGraph state machine, with human approval for sensitive tools.

    START -> plan --answer / failed / max_steps--> END
              ^ |--safe tool-----------------> act --+
              | +--sensitive tool--> approve --yes--> act
              |                         +--no: "rejected" observation--+
              +--------------------------------------------------------+

`plan` asks the model (through OUR provider layer, never a LangChain wrapper) for one JSON
decision: `{"tool": ..., "args": {...}}` or `{"answer": ...}`. `approve` calls LangGraph's
`interrupt()`: the run stops, its state is saved by the checkpointer under a `thread_id`, and a
later `Command(resume=True|False)` continues it from that exact point, possibly in another HTTP
request. A sensitive tool can therefore never run without a human decision.
"""

import json
import operator
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol, TypedDict, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agent.tools import DEFAULT_TOOLS, Tool, run_tool
from app.providers.base import Provider

DEFAULT_MAX_STEPS = 8
REJECTED_OBSERVATION = "rejected by a human reviewer: the action was not executed"

SYSTEM = (
    "You are a customer-support agent that completes the user's task with tools. Each turn, "
    'reply with JSON only: {"tool": "<name>", "args": {...}} to call one tool, or '
    '{"answer": "<final answer>"} when you are done. Use only the listed tools and only when '
    "needed. Sensitive tools need human approval; if an action is rejected, do not retry it: "
    "say so in your answer."
)

type AgentStatus = Literal["running", "awaiting_approval", "completed", "max_steps", "failed"]


class HistoryItem(TypedDict):
    tool: str
    args: dict[str, Any]
    sensitive: bool
    approved: bool | None
    observation: str


class PendingCall(TypedDict):
    tool: str
    args: dict[str, Any]
    sensitive: bool
    approved: bool | None


class AgentState(TypedDict):
    task: str
    max_steps: int
    steps: int
    status: str
    answer: str
    error: str | None
    pending: PendingCall | None
    # Annotated[..., operator.add] is a reducer: node updates are added to the old value.
    history: Annotated[list[HistoryItem], operator.add]
    input_tokens: Annotated[int, operator.add]
    output_tokens: Annotated[int, operator.add]
    cost_usd: Annotated[float, operator.add]


@dataclass(frozen=True, slots=True)
class Decision:
    tool: str | None = None
    args: dict[str, Any] | None = None
    answer: str | None = None


@dataclass(frozen=True, slots=True)
class AgentOutcome:
    thread_id: str
    status: AgentStatus
    task: str
    answer: str
    error: str | None
    pending: PendingCall | None
    history: list[HistoryItem]
    steps: int
    max_steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class UnknownThreadError(LookupError):
    pass


class NotAwaitingApprovalError(RuntimeError):
    pass


class Node(Protocol):
    def __call__(self, state: AgentState) -> Any: ...


def parse_decision(reply: str) -> Decision | None:
    """The first-to-last-brace JSON object in the reply, if it is a valid decision."""
    match = re.search(r"\{.*\}", reply, re.DOTALL)
    if match is None:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("answer"), str):
        return Decision(answer=data["answer"])
    tool, args = data.get("tool"), data.get("args", {})
    if isinstance(tool, str) and tool and isinstance(args, dict):
        return Decision(tool=tool, args=args)
    return None


def plan_prompt(task: str, tools: dict[str, Tool], history: list[HistoryItem]) -> str:
    lines = ["Tools:"]
    for tool in tools.values():
        flag = " [sensitive: needs human approval]" if tool.sensitive else ""
        args = ", ".join(f"{name}: {about}" for name, about in tool.args.items())
        lines.append(f"- {tool.name}({args}){flag}: {tool.description}")
    lines += ["", f"Task: {' '.join(task.split())}"]
    if history:
        lines.append("History:")
        for number, item in enumerate(history, 1):
            args_json = json.dumps(item["args"], sort_keys=True)
            lines.append(f"Step {number}: {item['tool']} {args_json}")
            lines.append(f"Observation: {item['observation']}")
    lines.append("Next decision (JSON only):")
    return "\n".join(lines)


class AgentGraph:
    """Builds the graph around one provider; the checkpointer may be shared across requests."""

    def __init__(
        self,
        provider: Provider,
        *,
        tools: dict[str, Tool] | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.provider = provider
        self.tools = tools if tools is not None else DEFAULT_TOOLS
        self.checkpointer = checkpointer if checkpointer is not None else InMemorySaver()
        self.graph = self._build()

    # ------------------------------------------------------------------------------ nodes

    async def _plan(self, state: AgentState) -> dict[str, Any]:
        if state["steps"] >= state["max_steps"]:
            return {"status": "max_steps"}
        generation = await self.provider.generate(
            plan_prompt(state["task"], self.tools, state["history"]),
            system=SYSTEM,
            temperature=0.0,
            max_tokens=512,
        )
        update: dict[str, Any] = {
            "steps": state["steps"] + 1,
            "input_tokens": generation.input_tokens,
            "output_tokens": generation.output_tokens,
            "cost_usd": generation.cost_usd,
        }
        decision = parse_decision(generation.text)
        if decision is None:
            error = f"invalid decision: {generation.text[:200]}"
            return {**update, "status": "failed", "error": error}
        if decision.answer is not None:
            return {**update, "status": "completed", "answer": decision.answer}
        name, args = cast(str, decision.tool), decision.args or {}
        tool = self.tools.get(name)
        if tool is None:  # a wrong choice the agent can recover from on the next step
            item = HistoryItem(
                tool=name, args=args, sensitive=False, approved=None,
                observation=f"error: unknown tool {name!r}",
            )  # fmt: skip
            return {**update, "history": [item]}
        pending = PendingCall(tool=name, args=args, sensitive=tool.sensitive, approved=None)
        return {**update, "pending": pending}

    def _approve(self, state: AgentState) -> dict[str, Any]:
        pending = cast(PendingCall, state["pending"])
        # Pauses the run here. On resume the node runs again from the top and `interrupt` returns
        # the value given to Command(resume=...), so nothing before it may have side effects.
        approved = bool(interrupt({"tool": pending["tool"], "args": pending["args"]}))
        if approved:
            return {"pending": {**pending, "approved": True}}
        item = HistoryItem(
            tool=pending["tool"], args=pending["args"], sensitive=True, approved=False,
            observation=REJECTED_OBSERVATION,
        )  # fmt: skip
        return {"pending": None, "history": [item]}

    def _act(self, state: AgentState) -> dict[str, Any]:
        pending = cast(PendingCall, state["pending"])
        observation = run_tool(self.tools[pending["tool"]], pending["args"])
        item = HistoryItem(
            tool=pending["tool"], args=pending["args"], sensitive=pending["sensitive"],
            approved=pending["approved"], observation=observation,
        )  # fmt: skip
        return {"pending": None, "history": [item]}

    @staticmethod
    def _after_plan(state: AgentState) -> str:
        if state["status"] != "running":
            return END
        pending = state["pending"]
        if pending is None:
            return "plan"  # unknown tool: let the model try again
        return "approve" if pending["sensitive"] else "act"

    @staticmethod
    def _after_approve(state: AgentState) -> str:
        return "act" if state["pending"] is not None else "plan"

    def _build(self) -> Any:
        builder = StateGraph(AgentState)
        builder.add_node("plan", cast(Node, self._plan))
        builder.add_node("approve", cast(Node, self._approve))
        builder.add_node("act", cast(Node, self._act))
        builder.add_edge(START, "plan")
        builder.add_conditional_edges("plan", self._after_plan, ["plan", "approve", "act", END])
        builder.add_conditional_edges("approve", self._after_approve, ["act", "plan"])
        builder.add_edge("act", "plan")
        return builder.compile(checkpointer=self.checkpointer)

    # -------------------------------------------------------------------------------- API

    @staticmethod
    def _config(thread_id: str, max_steps: int) -> dict[str, Any]:
        # Each step visits at most 3 nodes (plan, approve, act); LangGraph's recursion_limit is a
        # second guard behind our own max_steps.
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 3 * max_steps + 5}

    async def start(
        self, task: str, *, thread_id: str, max_steps: int = DEFAULT_MAX_STEPS
    ) -> AgentOutcome:
        initial: AgentState = {
            "task": task, "max_steps": max_steps, "steps": 0, "status": "running", "answer": "",
            "error": None, "pending": None, "history": [], "input_tokens": 0,
            "output_tokens": 0, "cost_usd": 0.0,
        }  # fmt: skip
        await self.graph.ainvoke(initial, self._config(thread_id, max_steps))
        return await self.outcome(thread_id)

    async def resume(self, thread_id: str, *, approved: bool) -> AgentOutcome:
        current = await self.outcome(thread_id)
        if current.status != "awaiting_approval":
            raise NotAwaitingApprovalError(thread_id)
        await self.graph.ainvoke(
            Command(resume=approved), self._config(thread_id, current.max_steps)
        )
        return await self.outcome(thread_id)

    async def outcome(self, thread_id: str) -> AgentOutcome:
        snapshot = await self.graph.aget_state({"configurable": {"thread_id": thread_id}})
        values = cast(AgentState, snapshot.values)
        if not values:
            raise UnknownThreadError(thread_id)
        # `next` lists the nodes still to run: non-empty only while paused at an interrupt.
        status = cast(AgentStatus, "awaiting_approval" if snapshot.next else values["status"])
        return AgentOutcome(
            thread_id=thread_id,
            status=status,
            task=values["task"],
            answer=values["answer"],
            error=values["error"],
            pending=values["pending"] if status == "awaiting_approval" else None,
            history=list(values["history"]),
            steps=values["steps"],
            max_steps=values["max_steps"],
            input_tokens=values["input_tokens"],
            output_tokens=values["output_tokens"],
            cost_usd=values["cost_usd"],
        )
