"""Builds the case-study report: a JSON document the web page renders as is.

Every number comes from stored runs and labels, and every finding is a sentence generated from
those numbers, so the page cannot claim more than the data shows. Runs with a fake provider are
flagged `offline_demo`: they exercise the pipeline and are not findings about real models.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.case_study.data import GENERAL_CATEGORY, KB_DOCUMENTS, PROMPTS
from app.case_study.plan import (
    COMPARED_METRICS,
    COMPARISONS,
    ComparisonSpec,
    Config,
    RunSlot,
    Subset,
)
from app.case_study.runner import find_run
from app.case_study.seed import Seeded
from app.models import DatasetCase, RagQuery, ResultStatus, Run, RunResult
from app.services.calibration import CLASSES, agreement
from app.services.datasets import cases_for
from app.services.labels import calibration_pairs
from app.services.metrics import METRICS, MetricValues, run_metric_values
from app.services.rubrics import parse_criteria
from app.services.stats import compare, summarize

SCHEMA_VERSION = 1
PerCase = Mapping[uuid.UUID, Sequence[float]]

LIMITATIONS = (
    "The knowledge base describes a fictional company written for this study, so models cannot "
    "know it from pre-training: the RAG advantage on those questions is large by construction "
    "and says little about RAG on real, partly known domains.",
    "One author wrote the cases, reference answers, prompts and rubrics; there is no independent "
    "review of the dataset.",
    "Scores come from an LLM judge. Its agreement with human labels is shown per rubric version; "
    "the human labels come from a single annotator, so they measure agreement with one person, "
    "not with a consensus.",
    "Confidence intervals bootstrap over these cases (paired by case for comparisons). They "
    "assume the cases are representative of the questions that matter; with about 100 cases, "
    "small differences are not detectable.",
    "Only small free-tier or local models were used, at one temperature; results do not "
    "transfer to other models, settings or providers.",
    "Latency depends on the provider's load and rate limiting at run time, and free tiers report "
    "no cost (0 USD), so cost comparisons are not meaningful here.",
)


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _subset(values: PerCase, case_ids: set[uuid.UUID] | None) -> PerCase:
    return values if case_ids is None else {k: v for k, v in values.items() if k in case_ids}


def _summary(values: PerCase) -> dict[str, Any] | None:
    summary = summarize(values)
    if summary is None:
        return None
    return {key: _round(value) for key, value in asdict(summary).items()}


async def _counts(session: AsyncSession, run_id: uuid.UUID) -> dict[str, int]:
    row = (
        await session.execute(
            select(
                func.count(RunResult.id),
                func.count(RunResult.id).filter(RunResult.status == ResultStatus.FAILED),
                func.count(RunResult.id).filter(RunResult.judge_error.is_not(None)),
                func.coalesce(func.sum(RunResult.input_tokens), 0),
                func.coalesce(func.sum(RunResult.output_tokens), 0),
            ).where(RunResult.run_id == run_id)
        )
    ).one()
    keys = ("results", "failed", "judge_errors", "input_tokens", "output_tokens")
    return dict(zip(keys, (int(value) for value in row), strict=True))


async def _routing(session: AsyncSession, run_id: uuid.UUID) -> dict[str, dict[str, int]]:
    """Per subset ("kb", "general"): how many answers the router sent to the bare model."""
    rows = await session.execute(
        select(DatasetCase.category, RagQuery.route, func.count(RunResult.id))
        .join(RagQuery, RagQuery.id == RunResult.rag_query_id)
        .join(DatasetCase, DatasetCase.id == RunResult.case_id)
        .where(RunResult.run_id == run_id)
        .group_by(DatasetCase.category, RagQuery.route)
    )
    routing = {subset: {"direct": 0, "total": 0} for subset in ("kb", "general")}
    for category, route, count in rows:
        subset = routing["general" if category == GENERAL_CATEGORY else "kb"]
        subset["total"] += int(count)
        subset["direct"] += int(count) if route == "direct" else 0
    return routing


async def _run_entry(
    session: AsyncSession,
    slot: RunSlot,
    run: Run | None,
    values: MetricValues | None,
    subsets: Mapping[Subset, set[uuid.UUID] | None],
    version_numbers: Mapping[str, int],
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "key": slot.key,
        "label": slot.label,
        "model_label": slot.model_label,
        "provider": slot.model.provider,
        "model": slot.model.model,
        "prompt": slot.prompt,
        "target": slot.target.value,
        "rubric_version": version_numbers[slot.rubric],
        "repetitions": slot.repetitions,
        "planned_repetitions": None,  # set when early stopping cut the run short (T27)
        "route_threshold": slot.route_threshold,
        "routing": None,
        "run_id": None,
        "status": "missing",
        "created_at": None,
        "finished_at": None,
        "counts": None,
        "metrics": {},
        "judge_score_by_subset": {},
    }
    if run is None or values is None:
        return entry
    entry["repetitions"] = run.repetitions
    entry["planned_repetitions"] = run.planned_repetitions
    entry.update(
        run_id=str(run.id),
        status=run.status.value,
        created_at=run.created_at.isoformat() if run.created_at else None,
        finished_at=run.finished_at.isoformat() if run.finished_at else None,
        counts=await _counts(session, run.id),
        metrics={
            name: summary for name in METRICS if (summary := _summary(values[name])) is not None
        },
        judge_score_by_subset={
            subset: _summary(_subset(values["judge_score"], ids))
            for subset, ids in subsets.items()
            if subset != "all"
        },
    )
    if slot.router:
        entry["routing"] = await _routing(session, run.id)
    return entry


def _comparison(
    spec: ComparisonSpec,
    values: Mapping[str, MetricValues],
    subsets: Mapping[Subset, set[uuid.UUID] | None],
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "key": spec.key,
        "question": spec.question,
        "baseline": spec.baseline,
        "candidate": spec.candidate,
        "subset": spec.subset,
        "metrics": {},
    }
    base, cand = values.get(spec.baseline), values.get(spec.candidate)
    if base is None or cand is None:
        return entry
    ids = subsets[spec.subset]
    for metric in COMPARED_METRICS:
        result = compare(_subset(base[metric], ids), _subset(cand[metric], ids))
        if result is not None:
            entry["metrics"][metric] = {
                **{key: _round(value) for key, value in asdict(result).items()},
                "significant": result.significant,
            }
    return entry


async def _calibration(session: AsyncSession, seeded: Seeded) -> list[dict[str, Any]]:
    versions = sorted(seeded.rubric_versions.values(), key=lambda v: v.version)
    pairs = await calibration_pairs(session, seeded.project.id, [v.id for v in versions])
    rows = await session.execute(
        select(RunResult.rubric_version_id, func.count(RunResult.id))
        .join(Run, Run.id == RunResult.run_id)
        .where(
            Run.project_id == seeded.project.id,
            RunResult.judge_score.is_not(None),
            RunResult.rubric_version_id.in_([v.id for v in versions]),
        )
        .group_by(RunResult.rubric_version_id)
    )
    judged = {version_id: count for version_id, count in rows}
    return [
        {
            "version": version.version,
            "note": version.note,
            "criteria": [criterion.name for criterion in parse_criteria(version.criteria)],
            "judged_results": int(judged.get(version.id, 0)),
            "judge_vs_human": asdict(agreement(pairs[version.id].judge_vs_human)),
            "retest": asdict(agreement(pairs[version.id].retest)),
        }
        for version in versions
    ]


def kappa_band(kappa: float | None) -> str:
    """Landis & Koch reading of kappa (same bands as the web calibration page)."""
    if kappa is None:
        return "undefined"
    if kappa < 0:
        return "worse than chance"
    for limit, band in ((0.2, "slight"), (0.4, "fair"), (0.6, "moderate"), (0.8, "substantial")):
        if kappa <= limit:
            return band
    return "almost perfect"


def _metric_sentence(question: str, metric: str, data: Mapping[str, Any]) -> str:
    names = {
        "judge_score": ("judge score", "{:.2f}", 1.0),
        "checks_pass_rate": ("check pass rate", "{:.0%}", 1.0),
        "latency_ms": ("latency (s)", "{:.2f}", 0.001),
    }
    name, fmt, scale = names[metric]
    diff = data["difference"] * scale
    low, high = data["ci_low"] * scale, data["ci_high"] * scale
    verdict = (
        "a significant difference"
        if data["significant"]
        else "not significant (the interval includes 0)"
    )
    signed = ("+" if diff >= 0 else "") + fmt.format(diff)
    return (
        f"{question}: {name} {fmt.format(data['candidate_mean'] * scale)} vs "
        f"{fmt.format(data['baseline_mean'] * scale)}, difference {signed} "
        f"(95% CI {fmt.format(low)} to {fmt.format(high)}, {data['n_cases']} paired cases): "
        f"{verdict}."
    )


def findings(report: Mapping[str, Any]) -> list[str]:
    """Plain-English sentences generated from the report's numbers, nothing else."""
    out: list[str] = []
    if report["offline_demo"]:
        out.append(
            "These results come from the offline fake provider. They show that the pipeline "
            "works end to end; they are not findings about any real model."
        )
    focus = {"prompt": ("judge_score", "checks_pass_rate"), "model": ("judge_score",),
             "rag": ("judge_score", "latency_ms"),
             "router": ("judge_score", "latency_ms")}  # fmt: skip
    for comparison in report["comparisons"]:
        for metric in focus[comparison["key"].split("-")[0]]:
            data = comparison["metrics"].get(metric)
            if data is not None:
                out.append(_metric_sentence(comparison["question"], metric, data))
    for run in report["runs"]:
        routing = run.get("routing")
        if routing and routing["kb"]["total"] and routing["general"]["total"]:
            kb, general = routing["kb"], routing["general"]
            out.append(
                f"{run['label']}: the router (threshold {run['route_threshold']}) sent "
                f"{general['direct']} of {general['total']} general answers and "
                f"{kb['direct']} of {kb['total']} knowledge-base answers to the bare model."
            )
        counts = run["counts"]
        if run["status"] == "missing":
            out.append(f"{run['label']}: no run yet.")
        elif counts and counts["results"] and counts["failed"] / counts["results"] >= 0.02:
            out.append(
                f"{run['label']}: {counts['failed']} of {counts['results']} generations failed "
                "(provider errors after retries); those cases are missing from its averages."
            )
        if counts and counts["judge_errors"]:
            out.append(
                f"{run['label']}: the judge returned no valid verdict for "
                f"{counts['judge_errors']} results; they have no judge score."
            )
    labelled = [v for v in report["calibration"]["versions"] if v["judge_vs_human"]["n"] > 0]
    if not labelled:
        out.append(
            "No human labels yet, so the judge is not calibrated: judge scores above are "
            "unvalidated."
        )
    for version in labelled:
        agreement_data = version["judge_vs_human"]
        out.append(
            f"Rubric v{version['version']}: judge and human agree on "
            f"{agreement_data['percent']:.0%} of {agreement_data['n']} labelled results "
            f"(Cohen's kappa {_kappa_text(agreement_data['kappa'])}, "
            f"{kappa_band(agreement_data['kappa'])})."
        )
    return out


def _kappa_text(kappa: float | None) -> str:
    return "undefined" if kappa is None else f"{kappa:.2f}"


async def build_report(
    session: AsyncSession,
    seeded: Seeded,
    slots: Sequence[RunSlot],
    config: Config,
    *,
    embedding: str,
    reranker: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    cases = await cases_for(session, seeded.dataset_version, "evaluation")
    kb_ids = {case.id for case in cases if case.category != GENERAL_CATEGORY}
    subsets: dict[Subset, set[uuid.UUID] | None] = {
        "all": None,
        "kb": kb_ids,
        "general": {case.id for case in cases} - kb_ids,
    }
    version_numbers = {key: v.version for key, v in seeded.rubric_versions.items()}

    runs: list[dict[str, Any]] = []
    values: dict[str, MetricValues] = {}
    for slot in slots:
        run = await find_run(session, seeded, slot, config.judge)
        if run is not None:
            values[slot.key] = await run_metric_values(session, run.id)
        runs.append(
            await _run_entry(session, slot, run, values.get(slot.key), subsets, version_numbers)
        )

    categories: dict[str, int] = {}
    for case in cases:
        categories[case.category] = categories.get(case.category, 0) + 1
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": (now or datetime.now(UTC)).isoformat(),
        "offline_demo": config.offline,
        "setup": {
            "preset": config.preset,
            "models": {"A": str(config.models[0]), "B": str(config.models[1])},
            "judge": str(config.judge),
            "embedding": embedding,
            "reranker": reranker,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "repetitions": config.repetitions,
            "prompts": dict(PROMPTS),
            "knowledge_base": [title for title, _ in KB_DOCUMENTS],
        },
        "dataset": {
            "name": config.dataset_name,
            "version": seeded.dataset_version.version,
            "cases": len(cases),
            "kb_cases": len(kb_ids),
            "general_cases": len(cases) - len(kb_ids),
            "categories": categories,
        },
        "runs": runs,
        "comparisons": [_comparison(spec, values, subsets) for spec in COMPARISONS],
        "calibration": {
            "rubric": seeded.rubric.name,
            "classes": [label.value for label in CLASSES],
            "versions": await _calibration(session, seeded),
        },
        "limitations": list(LIMITATIONS),
    }
    if reranker == "fake":
        report["limitations"].append(
            "Reranking used the offline lexical reranker (term overlap), not a cross-encoder."
        )
    report["findings"] = findings(report)
    return report
