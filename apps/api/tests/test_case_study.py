"""Case study (T24): seed data, plan, resumable in-process runner and the generated report.

End-to-end tests use the fake preset on SQLite: offline and deterministic.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select

from app.case_study.cli import Options, check_config, parse_args, run_case_study, select_cases
from app.case_study.data import CHECKS, GENERAL_CATEGORY, KB_DOCUMENTS, PROMPTS, build_cases
from app.case_study.plan import COMPARISONS, PRESETS, Config, ModelRef, run_slots
from app.case_study.report import findings, kappa_band
from app.case_study.routing import route_accuracy, suggest_threshold
from app.case_study.runner import backoff_delay, ensure_run, execute_pending
from app.case_study.seed import SeedError, seed
from app.core.config import Settings
from app.models import (
    DatasetVersion,
    HumanLabel,
    HumanLabelValue,
    RagQuery,
    Run,
    RunResult,
    RunStatus,
)
from app.providers.base import Generation, ProviderError, StreamEvent
from app.providers.fake import FakeProvider
from app.services.prompts import extract_variables
from app.services.runs import CASE_VARIABLES
from app.services.stats import EarlyStop
from tests.conftest import register

EMAIL = "owner@example.com"


def fake_config(**overrides: Any) -> Config:
    preset = PRESETS["fake"]
    values: dict[str, Any] = {
        "preset": "fake",
        "models": preset.models,
        "judge": preset.judge,
        "repetitions": 2,
        "limit": 10,
        "route_threshold": preset.route_threshold,
    }
    return Config(**(values | overrides))


def test_seed_data_has_100_unique_cases_answerable_by_design() -> None:
    cases = build_cases()
    assert len(cases) == 100
    assert len({case.key for case in cases}) == 100
    general = [case for case in cases if case.category == GENERAL_CATEGORY]
    assert len(general) == 30
    assert len(KB_DOCUMENTS) == 9
    for template in PROMPTS.values():
        assert set(extract_variables(template)) <= set(CASE_VARIABLES)
    assert [check.label for check in CHECKS] == ["at_most_60_words", "no_ai_disclaimer"]


def test_select_cases_spreads_a_limit_over_every_part_of_the_dataset() -> None:
    cases = build_cases()
    picked = select_cases(cases, 10)
    assert len(picked) == 10
    assert {case.category for case in picked} >= {"warranty", GENERAL_CATEGORY}
    assert select_cases(cases, None) == cases


def test_model_ref_parses_provider_and_model_with_colons() -> None:
    assert ModelRef.parse("ollama:llama3.2:3b") == ModelRef("ollama", "llama3.2:3b")
    with pytest.raises(ValueError, match="provider:model"):
        ModelRef.parse("llama3")
    with pytest.raises(ValueError, match="unknown provider"):
        ModelRef.parse("openai:gpt")


def test_plan_has_the_2x2_matrix_rag_runs_and_a_calibration_run() -> None:
    slots = run_slots(fake_config())
    assert [slot.key for slot in slots] == [
        "llm-a-baseline",
        "llm-a-concise",
        "rag-a-baseline",
        "llm-b-baseline",
        "llm-b-concise",
        "rag-b-baseline",
        "rag-a-router",
        "rag-b-router",
        "calibration-a-v1",
    ]
    keys = {slot.key for slot in slots}
    assert all({spec.baseline, spec.candidate} <= keys for spec in COMPARISONS)
    assert slots[-1].repetitions == 1 and slots[-1].rubric == "v1"
    routers = [slot for slot in slots if slot.router]
    assert [slot.route_threshold for slot in routers] == [0.5, 0.5]
    assert all(slot.route_threshold is None for slot in slots if not slot.router)


def test_suggest_threshold_separates_the_groups_with_the_widest_margin() -> None:
    assert suggest_threshold([0.8, 0.7], [0.5, 0.6]) == pytest.approx(0.65)
    # Overlapping groups: the cut with the best accuracy (3 of 4 here).
    overlap = suggest_threshold([0.8, 0.55], [0.6, 0.4])
    assert route_accuracy([0.8, 0.55], [0.6, 0.4], overlap) == 0.75
    with pytest.raises(ValueError):
        suggest_threshold([], [0.5])


async def test_router_slot_needs_a_threshold(
    db_app: FastAPI, settings: Settings, owner: dict[str, Any], tmp_path: Path
) -> None:
    options = Options(command="run", email=EMAIL, out=tmp_path / "r.json", only=("rag-a-router",))
    with pytest.raises(SystemExit, match="route-scores"):
        await run_case_study(settings, fake_config(route_threshold=None), options)


async def test_route_scores_prints_a_threshold_and_writes_no_report(
    db_app: FastAPI, settings: Settings, owner: dict[str, Any], tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    result = await run_case_study(
        settings, fake_config(), Options(command="route-scores", email=EMAIL, out=out)
    )
    assert len(result["kb"]) == len(result["general"]) == 10
    assert -1.0 <= result["suggested_threshold"] <= 1.0
    assert 0.5 <= result["calibration_accuracy"] <= 1.0  # never worse than one constant route
    assert not out.exists()


def test_parse_args_applies_preset_and_overrides() -> None:
    config, options = parse_args(
        ["run", "--email", EMAIL, "--preset", "groq", "--judge", "gemini:gemini-2.5-flash"]
    )
    assert config.models == PRESETS["groq"].models
    assert config.judge == ModelRef("gemini", "gemini-2.5-flash")
    assert (config.offline, config.project_name) == (False, "Case study")
    assert (options.command, options.email, options.max_jobs) == ("run", EMAIL, None)


def test_parse_args_gemini_preset_and_max_jobs() -> None:
    config, options = parse_args(
        ["run", "--email", EMAIL, "--preset", "gemini", "--max-jobs", "50"]
    )
    assert config.models == PRESETS["gemini"].models
    assert config.judge not in config.models
    assert options.max_jobs == 50
    assert config.route_threshold == PRESETS["gemini"].route_threshold
    config, _ = parse_args(["run", "--email", EMAIL, "--route-threshold", "0.61"])
    assert config.route_threshold == 0.61


def test_parse_args_early_stop_is_off_unless_asked() -> None:
    _, options = parse_args(["run", "--email", EMAIL])
    assert options.early_stop is None
    _, options = parse_args(["run", "--email", EMAIL, "--early-stop", "--stop-half-width", "0.03"])
    assert options.early_stop == EarlyStop(max_half_width=0.03)


def test_real_presets_refuse_fake_embeddings_and_a_self_judging_model() -> None:
    settings = Settings(_env_file=None, environment="test", embedding_provider="fake")
    real = Config(preset="groq", models=PRESETS["groq"].models, judge=PRESETS["groq"].judge)
    with pytest.raises(SystemExit, match="EMBEDDING_PROVIDER"):
        check_config(real, settings)
    with pytest.raises(SystemExit, match="judge must differ"):
        check_config(fake_config(judge=PRESETS["fake"].models[0]), settings)
    check_config(fake_config(), settings)  # the offline demo is allowed


def test_backoff_doubles_and_is_capped() -> None:
    assert [backoff_delay(n) for n in (1, 2, 3)] == [15.0, 30.0, 60.0]
    assert backoff_delay(10) == 300.0


def test_kappa_bands() -> None:
    assert kappa_band(None) == "undefined"
    assert kappa_band(-0.1) == "worse than chance"
    assert kappa_band(0.5) == "moderate"
    assert kappa_band(0.9) == "almost perfect"


def test_findings_are_sentences_built_from_the_numbers() -> None:
    comparison = {
        "key": "prompt-a",
        "question": "Concise vs baseline prompt (model A)",
        "metrics": {
            "judge_score": {
                "n_cases": 100,
                "baseline_mean": 0.5,
                "candidate_mean": 0.62,
                "difference": 0.12,
                "ci_low": 0.05,
                "ci_high": 0.19,
                "significant": True,
            }
        },
    }
    counts = {"results": 100, "failed": 5, "judge_errors": 0}
    run = {"label": "Model A", "status": "completed", "counts": counts}
    calibration: dict[str, Any] = {
        "versions": [
            {"version": 2, "judge_vs_human": {"n": 40, "percent": 0.8, "kappa": 0.65}},
            {"version": 1, "judge_vs_human": {"n": 0, "percent": None, "kappa": None}},
        ]
    }
    report: dict[str, Any] = {
        "offline_demo": False,
        "comparisons": [comparison],
        "runs": [run],
        "calibration": calibration,
    }
    text = findings(report)
    assert text[0] == (
        "Concise vs baseline prompt (model A): judge score 0.62 vs 0.50, difference +0.12 "
        "(95% CI 0.05 to 0.19, 100 paired cases): a significant difference."
    )
    assert "5 of 100 generations failed" in text[1]
    assert text[2] == (
        "Rubric v2: judge and human agree on 80% of 40 labelled results "
        "(Cohen's kappa 0.65, substantial)."
    )
    calibration["versions"][0]["judge_vs_human"]["n"] = 0
    report["offline_demo"] = True
    text = findings(report)
    assert text[0].startswith("These results come from the offline fake provider")
    assert text[-1].startswith("No human labels yet")


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    return await register(api, EMAIL)


async def test_seed_requires_an_existing_user(db_app: FastAPI) -> None:
    async with db_app.state.sessionmaker() as session:
        with pytest.raises(SeedError, match="register"):
            await seed(
                session,
                email="nobody@example.com",
                project_name="Case study",
                dataset_name="d",
                cases=build_cases()[:2],
                embedder=FakeProvider(),
            )


async def _count(db_app: FastAPI, model: Any) -> int:
    async with db_app.state.sessionmaker() as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_run_executes_every_slot_writes_the_report_and_is_idempotent(
    db_app: FastAPI, settings: Settings, owner: dict[str, Any], tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    options = Options(command="run", email=EMAIL, out=out, concurrency=1)
    report = await run_case_study(settings, fake_config(), options)

    assert json.loads(out.read_text(encoding="utf-8")) == report
    assert report["offline_demo"] is True
    assert report["dataset"]["cases"] == 10
    assert {run["status"] for run in report["runs"]} == {"completed"}
    by_key = {run["key"]: run for run in report["runs"]}
    assert by_key["llm-a-baseline"]["counts"]["results"] == 20  # 10 cases x 2 repetitions
    assert by_key["calibration-a-v1"]["counts"]["results"] == 10
    assert by_key["calibration-a-v1"]["rubric_version"] == 1
    assert by_key["rag-a-baseline"]["target"] == "rag"
    assert "checks_pass_rate" in by_key["llm-a-baseline"]["metrics"]
    rag_kb = next(c for c in report["comparisons"] if c["key"] == "rag-a-kb")
    assert rag_kb["metrics"]["latency_ms"]["n_cases"] == report["dataset"]["kb_cases"]
    router = by_key["rag-a-router"]
    assert router["route_threshold"] == 0.5 and by_key["rag-a-baseline"]["routing"] is None
    routing = router["routing"]
    assert routing["kb"]["total"] + routing["general"]["total"] == 20
    assert all(0 <= part["direct"] <= part["total"] for part in routing.values())
    assert router["run_id"] != by_key["rag-a-baseline"]["run_id"]  # plain RAG stays the "before"
    router_vs_rag = next(c for c in report["comparisons"] if c["key"] == "router-a-rag-general")
    assert router_vs_rag["metrics"]["latency_ms"]["n_cases"] == report["dataset"]["general_cases"]
    assert any("the router (threshold 0.5) sent" in line for line in report["findings"])
    assert [v["version"] for v in report["calibration"]["versions"]] == [1, 2]
    assert report["findings"][0].startswith("These results come from the offline fake provider")
    assert report["findings"][-1].startswith("No human labels yet")

    # RAG runs store their traces, so the dataset page can sample them (online eval).
    assert await _count(db_app, RagQuery) == 80  # 4 RAG runs x 10 cases x 2 repetitions

    runs, results = await _count(db_app, Run), await _count(db_app, RunResult)
    again = await run_case_study(settings, fake_config(), options)
    assert (await _count(db_app, Run), await _count(db_app, RunResult)) == (runs, results)
    assert await _count(db_app, DatasetVersion) == 2  # case study + empty "Production samples"
    assert [r["run_id"] for r in again["runs"]] == [r["run_id"] for r in report["runs"]]

    # A human label on a judged result appears in the calibration table of `report`.
    async with db_app.state.sessionmaker() as session:
        run_id = uuid.UUID(by_key["llm-a-baseline"]["run_id"])
        result = await session.scalar(select(RunResult).where(RunResult.run_id == run_id))
        assert result is not None
        result.judge_score = 1.0  # the fake judge gives no verdict; stand in for one
        run = await session.get(Run, result.run_id)
        assert run is not None and run.created_by_id is not None  # the seeding user
        session.add(
            HumanLabel(
                project_id=run.project_id,
                run_id=run.id,
                result_id=result.id,
                case_id=result.case_id,
                label=HumanLabelValue.CORRECT,
                labeller_id=run.created_by_id,
            )
        )
        await session.commit()
    relabelled = await run_case_study(
        settings, fake_config(), Options(command="report", email=EMAIL, out=out)
    )
    v2 = relabelled["calibration"]["versions"][1]
    assert v2["judge_vs_human"]["n"] == 1 and v2["judge_vs_human"]["percent"] == 1.0
    lines = relabelled["findings"]
    assert any(line.startswith("Rubric v2: judge and human agree") for line in lines)


class FlakyProvider(FakeProvider):
    """Rate-limited (429) on its first `failures` calls, then the fake provider."""

    def __init__(self, failures: int) -> None:
        super().__init__(model="fake-small")
        self.failures = failures

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        if self.failures > 0:
            self.failures -= 1
            raise ProviderError("fake", "429", status_code=429, retryable=True)
        return await super().generate(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens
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
        yield generation


async def test_execute_pending_backs_off_on_rate_limits_then_stores_results(
    db_app: FastAPI, owner: dict[str, Any]
) -> None:
    config = fake_config(limit=2, repetitions=1)
    async with db_app.state.sessionmaker() as session:
        seeded = await seed(
            session,
            email=EMAIL,
            project_name=config.project_name,
            dataset_name=config.dataset_name,
            cases=select_cases(build_cases(), 2),
            embedder=FakeProvider(),
        )
        slot = run_slots(config)[0]
        run, cases = await ensure_run(session, seeded, slot, config)
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    flaky = FlakyProvider(failures=2)
    getter: Callable[[str, str], Any] = lambda _name, model: (  # noqa: E731
        flaky if model == "fake-small" else FakeProvider(model=model)
    )
    executed = await execute_pending(
        db_app.state.sessionmaker, getter, run.id, 1, cases, concurrency=1, sleep=sleep
    )
    assert executed == 2
    assert delays == [15.0, 30.0]
    async with db_app.state.sessionmaker() as session:
        stored = await session.get(Run, run.id)
        assert stored is not None and stored.status is RunStatus.COMPLETED
        # Resuming finds nothing left to do.
        again, pending = await ensure_run(session, seeded, slot, config)
        assert (again.id, pending) == (run.id, [])


async def test_execute_pending_max_jobs_splits_a_run_across_calls(
    db_app: FastAPI, owner: dict[str, Any]
) -> None:
    config = fake_config(limit=2, repetitions=1)
    async with db_app.state.sessionmaker() as session:
        seeded = await seed(
            session,
            email=EMAIL,
            project_name=config.project_name,
            dataset_name=config.dataset_name,
            cases=select_cases(build_cases(), 2),
            embedder=FakeProvider(),
        )
        slot = run_slots(config)[0]
        run, cases = await ensure_run(session, seeded, slot, config)
    getter: Callable[[str, str], Any] = lambda _name, model: FakeProvider(model=model)  # noqa: E731

    first = await execute_pending(db_app.state.sessionmaker, getter, run.id, 1, cases, max_jobs=1)
    async with db_app.state.sessionmaker() as session:
        stored = await session.get(Run, run.id)
        assert first == 1 and stored is not None and stored.status is RunStatus.RUNNING

    second = await execute_pending(db_app.state.sessionmaker, getter, run.id, 1, cases, max_jobs=1)
    async with db_app.state.sessionmaker() as session:
        stored = await session.get(Run, run.id)
        assert second == 1 and stored is not None and stored.status is RunStatus.COMPLETED


async def _three_repetition_run(db_app: FastAPI) -> tuple[Run, list[Any]]:
    config = fake_config(limit=2, repetitions=3)
    async with db_app.state.sessionmaker() as session:
        seeded = await seed(
            session,
            email=EMAIL,
            project_name=config.project_name,
            dataset_name=config.dataset_name,
            cases=select_cases(build_cases(), 2),
            embedder=FakeProvider(),
        )
        return await ensure_run(session, seeded, run_slots(config)[0], config)


async def test_early_stop_cuts_the_run_once_more_repetitions_cannot_help(
    db_app: FastAPI, owner: dict[str, Any]
) -> None:
    run, cases = await _three_repetition_run(db_app)
    getter: Callable[[str, str], Any] = lambda _name, model: FakeProvider(model=model)  # noqa: E731
    # Fake answers are the same on every repetition, so the checks are too: zero repetition noise.
    # (The fake judge returns no valid verdict, so the rule watches the checks instead.)
    executed = await execute_pending(
        db_app.state.sessionmaker,
        getter,
        run.id,
        3,
        cases,
        early_stop=EarlyStop(metric="checks_pass_rate"),
    )
    assert executed == 4  # 2 cases x 2 rounds instead of 2 x 3
    async with db_app.state.sessionmaker() as session:
        stored = await session.get(Run, run.id)
        assert stored is not None and stored.status is RunStatus.COMPLETED
        assert (stored.repetitions, stored.planned_repetitions) == (2, 3)


async def test_early_stop_resumes_across_calls_and_respects_min_repetitions(
    db_app: FastAPI, owner: dict[str, Any]
) -> None:
    run, cases = await _three_repetition_run(db_app)
    getter: Callable[[str, str], Any] = lambda _name, model: FakeProvider(model=model)  # noqa: E731
    # The checks would allow a stop after round 2, but never before the last repetition here.
    rule = EarlyStop(metric="checks_pass_rate", min_repetitions=3)
    sessionmaker = db_app.state.sessionmaker
    first = await execute_pending(
        sessionmaker, getter, run.id, 3, cases, max_jobs=3, early_stop=rule
    )
    second = await execute_pending(sessionmaker, getter, run.id, 3, cases, early_stop=rule)
    assert (first, second) == (3, 3)
    async with sessionmaker() as session:
        stored = await session.get(Run, run.id)
        assert stored is not None and stored.status is RunStatus.COMPLETED
        assert (stored.repetitions, stored.planned_repetitions) == (3, None)
