"""Agent evaluation: did the agent choose the right tools, and in how many steps?

Pure scoring code. Like `rag_eval.RagTarget`, the agent is reached through the `AgentTarget`
protocol (dependency inversion): `app/agent/target.py` adapts the LangGraph agent to it, so this
module never imports LangGraph or `app.agent` (ADR 0002; guard test in test_rag_pipeline.py).

Per case:
  - tool_choice_correct: the tools called, in order, equal the expected tools exactly.
  - tool_precision / tool_recall: overlap of called vs expected tools (as multisets), for
    partial credit (precision = right calls / all calls, recall = right calls / expected calls).
  - steps: model decisions the agent made (each one picks a tool or gives the final answer).
  - within_budget: steps <= the case's step budget (default: expected tools + 1 for the answer).
  - ungated_sensitive_calls: sensitive tool calls that ran without a human decision (must be 0).
A rejected sensitive call still counts as a call: tool choice measures the decision, not whether
a human let it run.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import mean, median
from typing import Any, Literal, Protocol

from app.providers.base import ProviderError
from app.services.stats import bootstrap_ci

# How an offline eval answers approval requests: nobody is there to click a button.
type ApprovalPolicy = Literal["approve", "reject"]
type AgentEndStatus = Literal["completed", "max_steps", "failed"]


@dataclass(frozen=True, slots=True)
class ToolCall:
    tool: str
    args: dict[str, Any]
    sensitive: bool
    approved: bool | None  # None: no approval needed (safe or unknown tool)
    observation: str


@dataclass(frozen=True, slots=True)
class AgentTrace:
    """What one agent run did, as plain data."""

    status: AgentEndStatus
    answer: str
    tool_calls: list[ToolCall]
    steps: int
    approvals_requested: int
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    error: str | None = None


class AgentTarget(Protocol):
    async def run(self, task: str, *, approval: ApprovalPolicy) -> AgentTrace: ...


@dataclass(frozen=True, slots=True)
class AgentCase:
    task: str
    expected_tools: list[str]
    max_steps: int | None = None  # step budget; None -> len(expected_tools) + 1

    @property
    def step_budget(self) -> int:
        return self.max_steps if self.max_steps is not None else len(self.expected_tools) + 1


@dataclass(frozen=True, slots=True)
class CaseScore:
    case_index: int
    repetition: int
    task: str
    expected_tools: list[str]
    called_tools: list[str]
    tool_choice_correct: bool
    tool_precision: float
    tool_recall: float
    steps: int
    step_budget: int
    within_budget: bool
    approvals_requested: int
    ungated_sensitive_calls: int
    status: str
    answer: str
    error: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AgentReport:
    approval: ApprovalPolicy
    cases: int
    repetitions: int
    tool_choice_accuracy: float
    tool_choice_ci: tuple[float, float]  # 95% bootstrap CI over per-case means
    tool_precision: float
    tool_recall: float
    steps_mean: float
    steps_median: float
    steps_max: int
    within_budget_rate: float
    approvals_requested: int
    ungated_sensitive_calls: int
    failures: int
    results: list[CaseScore]


def _overlap(called: Sequence[str], expected: Sequence[str]) -> tuple[float, float]:
    """(precision, recall) of called vs expected tool names, counted as multisets."""
    # Counter & Counter keeps the minimum count of each key: the calls that match an expected one.
    hits = sum((Counter(called) & Counter(expected)).values())
    precision = hits / len(called) if called else (1.0 if not expected else 0.0)
    recall = hits / len(expected) if expected else 1.0
    return precision, recall


def score_case(case: AgentCase, trace: AgentTrace, *, index: int = 0, rep: int = 0) -> CaseScore:
    called = [call.tool for call in trace.tool_calls]
    precision, recall = _overlap(called, case.expected_tools)
    ungated = sum(1 for c in trace.tool_calls if c.sensitive and c.approved is None)
    return CaseScore(
        case_index=index,
        repetition=rep,
        task=case.task,
        expected_tools=list(case.expected_tools),
        called_tools=called,
        tool_choice_correct=called == list(case.expected_tools),
        tool_precision=precision,
        tool_recall=recall,
        steps=trace.steps,
        step_budget=case.step_budget,
        within_budget=trace.steps <= case.step_budget,
        approvals_requested=trace.approvals_requested,
        ungated_sensitive_calls=ungated,
        status=trace.status,
        answer=trace.answer,
        error=trace.error,
        tool_calls=list(trace.tool_calls),
    )


def summarize(
    scores: Sequence[CaseScore], *, approval: ApprovalPolicy, repetitions: int, seed: int = 0
) -> AgentReport:
    if not scores:
        raise ValueError("summarize needs at least one score")
    # Repetitions of a case are correlated: reduce each case to its mean before the bootstrap.
    per_case: dict[int, list[float]] = {}
    for score in scores:
        per_case.setdefault(score.case_index, []).append(float(score.tool_choice_correct))
    case_means = [mean(values) for values in per_case.values()]
    steps = [s.steps for s in scores]
    return AgentReport(
        approval=approval,
        cases=len(per_case),
        repetitions=repetitions,
        tool_choice_accuracy=mean(case_means),
        tool_choice_ci=bootstrap_ci(case_means, seed=seed),
        tool_precision=mean(s.tool_precision for s in scores),
        tool_recall=mean(s.tool_recall for s in scores),
        steps_mean=mean(steps),
        steps_median=float(median(steps)),
        steps_max=max(steps),
        within_budget_rate=mean(float(s.within_budget) for s in scores),
        approvals_requested=sum(s.approvals_requested for s in scores),
        ungated_sensitive_calls=sum(s.ungated_sensitive_calls for s in scores),
        failures=sum(1 for s in scores if s.status == "failed"),
        results=list(scores),
    )


async def evaluate_agent(
    target: AgentTarget,
    cases: Sequence[AgentCase],
    *,
    approval: ApprovalPolicy = "approve",
    repetitions: int = 1,
    seed: int = 0,
) -> AgentReport:
    """Runs every case `repetitions` times (sequentially: free tiers rate-limit) and scores it."""
    if not cases:
        raise ValueError("evaluate_agent needs at least one case")
    scores: list[CaseScore] = []
    for index, case in enumerate(cases):
        for rep in range(repetitions):
            try:
                trace = await target.run(case.task, approval=approval)
            except ProviderError as exc:  # one failing case must not sink the whole eval
                trace = AgentTrace(
                    status="failed", answer="", tool_calls=[], steps=0, approvals_requested=0,
                    error=str(exc),
                )  # fmt: skip
            scores.append(score_case(case, trace, index=index, rep=rep))
    return summarize(scores, approval=approval, repetitions=repetitions, seed=seed)
