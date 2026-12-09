"""T23 agent eval: tools, the LangGraph agent with approval interrupts, metrics and the API."""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.agent.cases import DEFAULT_CASES
from app.agent.fake_planner import KeywordPlannerProvider, plan_calls
from app.agent.graph import (
    REJECTED_OBSERVATION,
    AgentGraph,
    NotAwaitingApprovalError,
    UnknownThreadError,
    parse_decision,
)
from app.agent.sessions import AgentSessions, get_agent_sessions
from app.agent.target import GraphAgentTarget
from app.agent.tools import DEFAULT_TOOLS, run_tool
from app.providers.base import Embeddings, Generation, ProviderError, StreamEvent
from app.providers.fake import FakeProvider
from app.services.agent_eval import (
    AgentCase,
    AgentTrace,
    ApprovalPolicy,
    ToolCall,
    evaluate_agent,
    score_case,
)
from tests.conftest import register
from tests.test_tenancy_api import _join, _project


class ScriptedProvider:
    """Replies with the given decisions in order (JSON-encoded unless already a string)."""

    name = "scripted"
    model = "scripted-1"

    def __init__(self, replies: Sequence[dict[str, Any] | str]) -> None:
        self.replies = [r if isinstance(r, str) else json.dumps(r) for r in replies]
        self.prompts: list[str] = []

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        self.prompts.append(prompt)
        text = self.replies[len(self.prompts) - 1]
        return Generation(text, self.name, self.model, 10, 5, 1.0, 0.001)

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield await self.generate(prompt)

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


# ------------------------------------------------------------------------------------ tools


def test_tools_are_deterministic_and_report_bad_arguments() -> None:
    tools = DEFAULT_TOOLS
    assert run_tool(tools["get_order_status"], {"order_id": "a100"}).startswith(
        "Order A100 is shipped via UPS"
    )
    assert run_tool(tools["calculator"], {"expression": "3 * 19.99 + 4.5"}) == (
        "3 * 19.99 + 4.5 = 64.47"
    )
    assert run_tool(tools["calculator"], {"expression": "__import__('os')"}).startswith("error:")
    assert "30 days" in run_tool(tools["search_kb"], {"query": "return policy"})
    assert run_tool(tools["refund_order"], {"order_id": "A102", "amount": 99}).startswith("error:")
    assert run_tool(tools["refund_order"], {"order_id": "A999", "amount": 1}) == (
        "error: order A999 not found"
    )
    assert run_tool(tools["send_email"], {"to": "nope", "subject": "x"}).startswith("error:")
    assert {name for name, tool in tools.items() if tool.sensitive} == {
        "refund_order",
        "send_email",
    }


def test_parse_decision() -> None:
    assert parse_decision('Sure! {"tool": "calculator", "args": {"expression": "1+1"}}') == (
        parse_decision('{"tool": "calculator", "args": {"expression": "1+1"}}')
    )
    assert parse_decision('{"answer": "42"}') is not None
    assert parse_decision("no json here") is None
    assert parse_decision('{"tool": "x", "args": "oops"}') is None


# ------------------------------------------------------------------------------- the graph


async def test_safe_tools_run_without_approval() -> None:
    provider = ScriptedProvider(
        [{"tool": "get_order_status", "args": {"order_id": "A101"}}, {"answer": "Processing."}]
    )
    outcome = await AgentGraph(provider).start("Where is A101?", thread_id="t1")

    assert outcome.status == "completed" and outcome.answer == "Processing."
    assert [(h["tool"], h["approved"]) for h in outcome.history] == [("get_order_status", None)]
    assert outcome.steps == 2 and outcome.input_tokens == 20 and outcome.cost_usd == 0.002
    assert "Observation: Order A101 is processing" in provider.prompts[1]


async def test_sensitive_tool_pauses_until_approved() -> None:
    refund = {"tool": "refund_order", "args": {"order_id": "A102", "amount": 25}}
    provider = ScriptedProvider([refund, {"answer": "Refunded."}])
    graph = AgentGraph(provider)

    paused = await graph.start("Refund A102", thread_id="t2")

    assert paused.status == "awaiting_approval"
    assert paused.pending is not None and paused.pending["tool"] == "refund_order"
    assert paused.history == []  # nothing ran yet
    assert len(provider.prompts) == 1

    done = await graph.resume("t2", approved=True)

    assert done.status == "completed" and done.pending is None
    assert done.history[0]["approved"] is True
    assert done.history[0]["observation"] == "Refund of $25.00 issued for order A102 (simulated)."
    with pytest.raises(NotAwaitingApprovalError):
        await graph.resume("t2", approved=True)
    with pytest.raises(UnknownThreadError):
        await graph.outcome("missing")


async def test_rejected_tool_is_not_executed_and_the_agent_is_told() -> None:
    email = {"tool": "send_email", "args": {"to": "a@b.co", "subject": "Hi", "body": "x"}}
    provider = ScriptedProvider([email, {"answer": "Not sent."}])
    graph = AgentGraph(provider)
    await graph.start("Email a@b.co", thread_id="t3")

    done = await graph.resume("t3", approved=False)

    assert done.status == "completed"
    assert done.history[0]["approved"] is False
    assert done.history[0]["observation"] == REJECTED_OBSERVATION
    assert f"Observation: {REJECTED_OBSERVATION}" in provider.prompts[1]


async def test_unknown_tool_invalid_reply_and_step_cap() -> None:
    unknown = AgentGraph(ScriptedProvider([{"tool": "rm_rf", "args": {}}, {"answer": "ok"}]))
    outcome = await unknown.start("x", thread_id="u")
    assert outcome.status == "completed"
    assert outcome.history[0]["observation"] == "error: unknown tool 'rm_rf'"

    invalid = await AgentGraph(ScriptedProvider(["I think I should..."])).start("x", thread_id="i")
    assert invalid.status == "failed" and invalid.error is not None

    looping = ScriptedProvider([{"tool": "search_kb", "args": {"query": "q"}}] * 5)
    capped = await AgentGraph(looping).start("x", thread_id="c", max_steps=3)
    assert capped.status == "max_steps" and capped.steps == 3 and len(capped.history) == 3


async def test_fake_provider_text_is_not_a_decision() -> None:
    outcome = await AgentGraph(FakeProvider()).start("anything", thread_id="f")
    assert outcome.status == "failed"


# ----------------------------------------------------------------------------------- metrics


def _trace(*tools: str, steps: int, sensitive: bool = False) -> AgentTrace:
    calls = [ToolCall(t, {}, sensitive, None, "obs") for t in tools]
    return AgentTrace("completed", "a", calls, steps, approvals_requested=0)


def test_score_case_metrics() -> None:
    case = AgentCase("t", ["get_order_status", "refund_order"])
    exact = score_case(case, _trace("get_order_status", "refund_order", steps=3))
    assert exact.tool_choice_correct and exact.tool_precision == exact.tool_recall == 1.0
    assert exact.within_budget and exact.step_budget == 3

    partial = score_case(case, _trace("refund_order", "search_kb", "search_kb", steps=4))
    assert not partial.tool_choice_correct
    assert partial.tool_precision == pytest.approx(1 / 3) and partial.tool_recall == 0.5
    assert not partial.within_budget

    no_tools = score_case(AgentCase("joke", []), _trace(steps=1))
    assert no_tools.tool_choice_correct and no_tools.tool_precision == 1.0

    ungated = score_case(case, _trace("refund_order", steps=2, sensitive=True))
    assert ungated.ungated_sensitive_calls == 1


async def test_default_suite_with_keyword_planner_reports_accuracy_and_steps() -> None:
    target = GraphAgentTarget(KeywordPlannerProvider())

    report = await evaluate_agent(target, DEFAULT_CASES, approval="approve", repetitions=2)

    # One case is missed on purpose (it emails without checking the order first).
    assert report.cases == 10 and len(report.results) == 20
    assert report.tool_choice_accuracy == pytest.approx(0.9)
    low, high = report.tool_choice_ci
    assert low <= 0.9 <= high
    assert report.steps_max == 3 and report.steps_mean == pytest.approx(2.3)
    assert report.within_budget_rate == 1.0
    # 2 refunds + 2 emails per repetition, each paused for approval; none ran ungated.
    assert report.approvals_requested == 8 and report.ungated_sensitive_calls == 0
    assert report.failures == 0


async def test_rejection_policy_keeps_tool_choice_but_blocks_actions() -> None:
    report = await evaluate_agent(
        GraphAgentTarget(KeywordPlannerProvider()), DEFAULT_CASES, approval="reject"
    )

    refund = report.results[3]
    assert refund.called_tools == ["get_order_status", "refund_order"]
    assert refund.tool_calls[-1].approved is False
    assert "rejected" in refund.answer
    assert report.tool_choice_accuracy == pytest.approx(0.9)


async def test_provider_errors_become_failed_cases() -> None:
    class Broken:
        async def run(self, task: str, *, approval: ApprovalPolicy) -> AgentTrace:
            raise ProviderError("fake", "rate limited", retryable=True)

    report = await evaluate_agent(Broken(), [AgentCase("t", [])])
    assert report.failures == 1 and report.results[0].error == "fake: rate limited"


def test_keyword_planner_rules() -> None:
    assert [tool for tool, _ in plan_calls("Refund $25 on order A102")] == [
        "get_order_status",
        "refund_order",
    ]
    assert plan_calls("Tell me a joke") == []


# --------------------------------------------------------------------------------------- API


@pytest.fixture
def sessions(db_app: FastAPI) -> AgentSessions:
    registry = AgentSessions()
    db_app.dependency_overrides[get_agent_sessions] = lambda: registry
    return registry


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


def _url(user: dict[str, Any], path: str) -> str:
    return f"/projects/{user['project_id']}/agent{path}"


async def test_api_session_pauses_for_approval_then_resumes(
    api: AsyncClient, owner: dict[str, Any], sessions: AgentSessions
) -> None:
    headers = owner["headers"]
    started = await api.post(
        _url(owner, "/sessions"),
        json={"task": "Refund $25 on order A102, it arrived damaged."},
        headers=headers,
    )

    assert started.status_code == 201, started.text
    body = started.json()
    assert body["status"] == "awaiting_approval"
    assert body["pending"] == {"tool": "refund_order", "args": {"order_id": "A102", "amount": 25.0}}
    assert [h["tool"] for h in body["history"]] == ["get_order_status"]
    assert (body["provider"], body["model"]) == ("fake", "fake-agent")

    decided = await api.post(
        _url(owner, f"/sessions/{body['thread_id']}/decision"),
        json={"approved": True},
        headers=headers,
    )

    assert decided.status_code == 200, decided.text
    done = decided.json()
    assert done["status"] == "completed" and done["pending"] is None
    assert done["history"][-1]["approved"] is True
    assert "Refund of $25.00" in done["answer"]

    again = await api.post(
        _url(owner, f"/sessions/{body['thread_id']}/decision"),
        json={"approved": True},
        headers=headers,
    )
    assert again.status_code == 409


async def test_api_sessions_are_tenant_scoped_and_need_member(
    api: AsyncClient, owner: dict[str, Any], sessions: AgentSessions
) -> None:
    started = await api.post(
        _url(owner, "/sessions"),
        json={"task": "Email bob@example.com that 2 + 2 = 4."},
        headers=owner["headers"],
    )
    thread_id = started.json()["thread_id"]
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    outsider = await register(api, "eve@evil.com", org="Evil")
    outsider["project_id"] = await _project(api, outsider)

    as_viewer = await api.post(
        _url(owner, "/sessions"), json={"task": "x"}, headers=viewer["headers"]
    )
    foreign = await api.post(
        _url(outsider, f"/sessions/{thread_id}/decision"),
        json={"approved": True},
        headers=outsider["headers"],
    )
    unknown = await api.post(
        _url(owner, "/sessions/nope/decision"), json={"approved": True}, headers=owner["headers"]
    )

    assert as_viewer.status_code == 403
    assert foreign.status_code == 404 and unknown.status_code == 404


async def test_api_eval_reports_tool_choice_and_steps(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    tools = await api.get(_url(owner, "/tools"), headers=owner["headers"])
    default = await api.post(_url(owner, "/eval"), json={}, headers=owner["headers"])
    custom = await api.post(
        _url(owner, "/eval"),
        json={
            "cases": [
                {"task": "What is the status of order A100?", "expected_tools": ["search_kb"]}
            ],
            "approval": "reject",
        },
        headers=owner["headers"],
    )

    assert {t["name"] for t in tools.json() if t["sensitive"]} == {"refund_order", "send_email"}
    assert default.status_code == 200, default.text
    report = default.json()
    assert report["tool_choice_accuracy"] == pytest.approx(0.9)
    assert report["approvals_requested"] == 4 and report["ungated_sensitive_calls"] == 0
    assert report["steps_max"] == 3 and len(report["results"]) == 10
    assert custom.json()["tool_choice_accuracy"] == 0.0
    assert custom.json()["results"][0]["called_tools"] == ["get_order_status"]
