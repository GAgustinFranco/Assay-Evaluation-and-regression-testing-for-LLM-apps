"""Agent eval API: run the tool-using agent with human approval, and score tool choice/steps.

- `GET  /agent/tools`: the sandbox tools and which ones are sensitive.
- `POST /agent/sessions`: start the agent on a task. It stops with `awaiting_approval` before
  any sensitive tool call; `POST /agent/sessions/{thread_id}/decision` approves or rejects it.
- `POST /agent/eval`: run a suite (default: `app.agent.cases`) with an approval policy and get
  tool-choice accuracy (+95% CI), precision/recall and step counts.

Members only (spends provider quota). Nothing is stored in Postgres: sessions live in memory.
With provider "fake" the agent uses the deterministic keyword planner (offline demo).
"""

import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agent.cases import DEFAULT_CASES
from app.agent.fake_planner import KeywordPlannerProvider
from app.agent.graph import (
    DEFAULT_MAX_STEPS,
    AgentGraph,
    AgentOutcome,
    NotAwaitingApprovalError,
    UnknownThreadError,
)
from app.agent.sessions import AgentSession, AgentSessions, get_agent_sessions
from app.agent.target import GraphAgentTarget
from app.agent.tools import DEFAULT_TOOLS
from app.api.deps import ProjectAccess, SettingsDep, not_found, require_project_role
from app.core.config import ProviderName, Settings
from app.models import Role
from app.providers.base import Provider, ProviderError
from app.providers.factory import build_provider, default_model
from app.services.agent_eval import AgentCase, evaluate_agent

router = APIRouter(prefix="/projects/{project_id}/agent", tags=["agent"])

ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]
SessionsDep = Annotated[AgentSessions, Depends(get_agent_sessions)]

AgentProviderFactory = Callable[[ProviderName, str], Provider]


def get_agent_provider_factory(settings: SettingsDep) -> AgentProviderFactory:
    def build(name: ProviderName, model: str) -> Provider:
        if name == "fake":
            return KeywordPlannerProvider(model=model)
        return build_provider(name, settings, model=model)

    return build


FactoryDep = Annotated[AgentProviderFactory, Depends(get_agent_provider_factory)]


class ToolOut(BaseModel):
    name: str
    description: str
    args: dict[str, str]
    sensitive: bool


class ModelChoice(BaseModel):
    provider: ProviderName | None = None  # default: LLM_PROVIDER
    model: str | None = Field(default=None, min_length=1, max_length=200)


class SessionCreate(ModelChoice):
    task: str = Field(min_length=1, max_length=2000)
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=20)


class Decision(BaseModel):
    approved: bool


class StepOut(BaseModel):
    tool: str
    args: dict[str, Any]
    sensitive: bool
    approved: bool | None
    observation: str


class PendingOut(BaseModel):
    tool: str
    args: dict[str, Any]


class SessionOut(BaseModel):
    thread_id: str
    status: Literal["awaiting_approval", "completed", "max_steps", "failed"]
    task: str
    answer: str
    error: str | None
    pending: PendingOut | None
    history: list[StepOut]
    steps: int
    max_steps: int
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


class CaseIn(BaseModel):
    task: str = Field(min_length=1, max_length=2000)
    expected_tools: list[str] = Field(max_length=20)
    max_steps: int | None = Field(default=None, ge=1, le=20)


class EvalRequest(ModelChoice):
    cases: list[CaseIn] | None = Field(default=None, min_length=1, max_length=100)
    approval: Literal["approve", "reject"] = "approve"
    repetitions: int = Field(default=1, ge=1, le=5)
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=20)


class CaseResultOut(BaseModel):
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


class EvalReportOut(BaseModel):
    provider: str
    model: str
    approval: Literal["approve", "reject"]
    cases: int
    repetitions: int
    tool_choice_accuracy: float
    tool_choice_ci: tuple[float, float]
    tool_precision: float
    tool_recall: float
    steps_mean: float
    steps_median: float
    steps_max: int
    within_budget_rate: float
    approvals_requested: int
    ungated_sensitive_calls: int
    failures: int
    results: list[CaseResultOut]


def _provider(
    factory: AgentProviderFactory, settings: Settings, name: ProviderName, model: str
) -> Provider:
    try:
        return factory(name, model)
    except ValueError as exc:  # e.g. GEMINI_API_KEY missing
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


def _model(settings: Settings, choice: ModelChoice) -> tuple[ProviderName, str]:
    name = choice.provider or settings.llm_provider
    if choice.model:
        return name, choice.model
    return name, "fake-agent" if name == "fake" else default_model(name, settings)


def _provider_failed(exc: ProviderError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc))


def _session_out(outcome: AgentOutcome, session: AgentSession) -> SessionOut:
    pending = outcome.pending
    return SessionOut(
        thread_id=outcome.thread_id,
        status=outcome.status if outcome.status != "running" else "failed",
        task=outcome.task,
        answer=outcome.answer,
        error=outcome.error,
        pending=PendingOut(tool=pending["tool"], args=pending["args"]) if pending else None,
        history=[StepOut(**item) for item in outcome.history],
        steps=outcome.steps,
        max_steps=outcome.max_steps,
        provider=session.provider,
        model=session.model,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
        cost_usd=outcome.cost_usd,
    )


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(access: ProjectMember) -> list[ToolOut]:
    return [
        ToolOut(name=t.name, description=t.description, args=t.args, sensitive=t.sensitive)
        for t in DEFAULT_TOOLS.values()
    ]


@router.post("/sessions", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
async def start_session(
    body: SessionCreate,
    access: ProjectMember,
    settings: SettingsDep,
    factory: FactoryDep,
    sessions: SessionsDep,
) -> SessionOut:
    name, model = _model(settings, body)
    provider = _provider(factory, settings, name, model)
    thread_id = uuid.uuid4().hex
    session = AgentSession(project_id=access.project.id, provider=name, model=model)
    try:
        graph = AgentGraph(provider, checkpointer=sessions.checkpointer)
        outcome = await graph.start(body.task, thread_id=thread_id, max_steps=body.max_steps)
    except ProviderError as exc:
        raise _provider_failed(exc) from exc
    finally:
        await provider.aclose()
    if outcome.status == "awaiting_approval":
        sessions.add(thread_id, session)  # only paused sessions need to be remembered
    return _session_out(outcome, session)


@router.post("/sessions/{thread_id}/decision", response_model=SessionOut)
async def decide(
    thread_id: str,
    body: Decision,
    access: ProjectMember,
    settings: SettingsDep,
    factory: FactoryDep,
    sessions: SessionsDep,
) -> SessionOut:
    session = sessions.get(thread_id, access.project.id)
    if session is None:
        raise not_found("Agent session")
    provider = _provider(factory, settings, session.provider, session.model)
    try:
        graph = AgentGraph(provider, checkpointer=sessions.checkpointer)
        outcome = await graph.resume(thread_id, approved=body.approved)
    except UnknownThreadError as exc:
        raise not_found("Agent session") from exc
    except NotAwaitingApprovalError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is not awaiting approval") from exc
    except ProviderError as exc:
        raise _provider_failed(exc) from exc
    finally:
        await provider.aclose()
    return _session_out(outcome, session)


@router.post("/eval", response_model=EvalReportOut)
async def run_agent_eval(
    body: EvalRequest, access: ProjectMember, settings: SettingsDep, factory: FactoryDep
) -> EvalReportOut:
    name, model = _model(settings, body)
    cases = (
        [AgentCase(c.task, c.expected_tools, c.max_steps) for c in body.cases]
        if body.cases
        else DEFAULT_CASES
    )
    provider = _provider(factory, settings, name, model)
    try:
        report = await evaluate_agent(
            GraphAgentTarget(provider, max_steps=body.max_steps),
            cases,
            approval=body.approval,
            repetitions=body.repetitions,
        )
    finally:
        await provider.aclose()
    results = [
        CaseResultOut.model_validate(score, from_attributes=True) for score in report.results
    ]
    return EvalReportOut(
        provider=name,
        model=model,
        approval=report.approval,
        cases=report.cases,
        repetitions=report.repetitions,
        tool_choice_accuracy=report.tool_choice_accuracy,
        tool_choice_ci=report.tool_choice_ci,
        tool_precision=report.tool_precision,
        tool_recall=report.tool_recall,
        steps_mean=report.steps_mean,
        steps_median=report.steps_median,
        steps_max=report.steps_max,
        within_budget_rate=report.within_budget_rate,
        approvals_requested=report.approvals_requested,
        ungated_sensitive_calls=report.ungated_sensitive_calls,
        failures=report.failures,
        results=results,
    )
