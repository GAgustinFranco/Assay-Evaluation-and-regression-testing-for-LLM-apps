"""Command line of the case study: `uv run python -m app.case_study <command> --email ...`.

`run` seeds (idempotently), executes the missing parts of every run and writes the report.
`report` only rebuilds the report, e.g. after labelling results in the web Review queue.
`route-scores` embeds held-out questions and prints the RAG router threshold they suggest (T26);
it writes no report.
Like the ARQ worker, this is a composition root: it builds providers and the RAG pipeline target
and injects them into the eval engine.
"""

import argparse
import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.case_study.data import build_cases
from app.case_study.plan import PRESETS, Config, ModelRef, run_slots
from app.case_study.report import build_report
from app.case_study.routing import calibrate
from app.case_study.runner import ensure_run, execute_pending
from app.case_study.seed import seed
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_sessionmaker
from app.observability.langfuse import LangfuseExporter
from app.providers.factory import provider_for
from app.rag.rerank import build_reranker
from app.rag.store import embedding_model
from app.rag.target import PipelineRagTarget
from app.services.datasets import CaseIn
from app.services.stats import EarlyStop
from app.worker import ProviderCache

logger = logging.getLogger("app.case_study")

# apps/api/app/case_study/cli.py -> apps/web/content/case-study.json
DEFAULT_OUT = Path(__file__).resolve().parents[3] / "web" / "content" / "case-study.json"


@dataclass(frozen=True)
class Options:
    command: Literal["run", "report", "route-scores"]
    email: str
    out: Path = DEFAULT_OUT
    concurrency: int = 2
    max_attempts: int = 4
    max_jobs: int | None = None  # per run slot; None = all pending jobs
    fresh: bool = False
    only: tuple[str, ...] = ()  # slot keys; empty = all
    early_stop: EarlyStop | None = None  # T27; None = always run every repetition


def select_cases(cases: list[CaseIn], limit: int | None) -> list[CaseIn]:
    """All cases, or `limit` evenly spaced ones (so a smoke run covers every category)."""
    if limit is None or limit >= len(cases):
        return cases
    step = len(cases) / limit
    return [cases[int(index * step)] for index in range(limit)]


def check_config(config: Config, settings: Settings) -> None:
    """Refuse setups whose numbers would be meaningless as findings."""
    if not config.offline and settings.embedding_provider == "fake":
        raise SystemExit(
            "EMBEDDING_PROVIDER is 'fake' (random vectors): set it to 'ollama' or 'gemini' for "
            "a real case study, or use --preset fake for an offline demo."
        )
    if config.judge in config.models:
        raise SystemExit("the judge must differ from both evaluated models (self-preference)")


async def run_case_study(settings: Settings, config: Config, options: Options) -> dict[str, Any]:
    check_config(config, settings)
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    exporter = LangfuseExporter.from_settings(settings)
    providers = ProviderCache(settings, exporter)
    embedder = provider_for("embedding", settings)
    reranker = build_reranker(settings)
    rag_target = PipelineRagTarget(embedder=embedder, reranker=reranker, exporter=exporter)
    try:
        async with sessionmaker() as session:
            seeded = await seed(
                session,
                email=options.email,
                project_name=config.project_name,
                dataset_name=config.dataset_name,
                cases=select_cases(build_cases(), config.limit),
                embedder=embedder,
            )
        if options.command == "route-scores":
            async with sessionmaker() as session:
                scores = await calibrate(session, seeded.collection, embedder)
            result = {
                "embedding": f"{embedder.name}:{embedding_model(embedder)}",
                "kb": [round(score, 4) for score in scores.kb],
                "general": [round(score, 4) for score in scores.general],
                "suggested_threshold": round(scores.threshold, 4),
                "calibration_accuracy": scores.accuracy,
            }
            print(json.dumps(result, indent=2))
            return result
        slots = run_slots(config)
        if options.command == "run":
            for slot in slots:
                if options.only and slot.key not in options.only:
                    continue
                async with sessionmaker() as session:
                    run, cases = await ensure_run(
                        session, seeded, slot, config, fresh=options.fresh
                    )
                logger.info("%s: run %s (%s)", slot.key, run.id, run.status.value)
                if cases:
                    executed = await execute_pending(
                        sessionmaker,
                        providers.get,
                        run.id,
                        run.repetitions,
                        cases,
                        rag_target=rag_target,
                        concurrency=options.concurrency,
                        max_attempts=options.max_attempts,
                        max_jobs=options.max_jobs,
                        early_stop=options.early_stop,
                    )
                    logger.info("%s: executed %d jobs", slot.key, executed)
        async with sessionmaker() as session:
            report = await build_report(
                session,
                seeded,
                slots,
                config,
                embedding=f"{embedder.name}:{embedding_model(embedder)}",
                reranker=reranker.name,
            )
    finally:
        await rag_target.aclose()
        await providers.aclose()
        await engine.dispose()
    options.out.parent.mkdir(parents=True, exist_ok=True)
    # Bytes with "\n" line endings: the repo uses LF, also on Windows.
    options.out.write_bytes((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode())
    logger.info("report written to %s", options.out)
    return report


def parse_args(argv: list[str] | None = None) -> tuple[Config, Options]:
    parser = argparse.ArgumentParser(prog="python -m app.case_study", description=__doc__)
    parser.add_argument("command", choices=("run", "report", "route-scores"))
    parser.add_argument("--email", required=True, help="Existing user; owns the project.")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="fake")
    parser.add_argument("--model-a", type=ModelRef.parse, help="provider:model override")
    parser.add_argument("--model-b", type=ModelRef.parse, help="provider:model override")
    parser.add_argument("--judge", type=ModelRef.parse, help="provider:model override")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--calibration-repetitions", type=int, default=1)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=300)
    parser.add_argument("--limit", type=int, help="Use N evenly spaced cases (smoke run).")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-attempts", type=int, default=4)
    parser.add_argument(
        "--max-jobs", type=int, help="Execute at most N jobs per run (split a run across days)."
    )
    parser.add_argument("--fresh", action="store_true", help="New runs even if finished ones exist")
    parser.add_argument("--only", nargs="*", default=[], help="Slot keys to execute")
    parser.add_argument(
        "--route-threshold",
        type=float,
        help="RAG router threshold for the router slots. Default: the preset's.",
    )
    defaults = EarlyStop()
    parser.add_argument(
        "--early-stop",
        action="store_true",
        help="Stop a run's repetitions once its CI is tight enough (cost-aware sampling).",
    )
    parser.add_argument("--stop-metric", default=defaults.metric, help="Metric the rule watches.")
    parser.add_argument(
        "--stop-half-width",
        type=float,
        default=defaults.max_half_width,
        help="Stop when the 95%% CI half-width is at most this.",
    )
    parser.add_argument(
        "--stop-noise-se",
        type=float,
        default=defaults.max_noise_se,
        help="Stop when repetition noise adds at most this standard error.",
    )
    parser.add_argument("--min-repetitions", type=int, default=defaults.min_repetitions)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    preset = PRESETS[args.preset]
    config = Config(
        preset=args.preset,
        models=(args.model_a or preset.models[0], args.model_b or preset.models[1]),
        judge=args.judge or preset.judge,
        repetitions=args.repetitions,
        calibration_repetitions=args.calibration_repetitions,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        limit=args.limit,
        route_threshold=(
            args.route_threshold if args.route_threshold is not None else preset.route_threshold
        ),
    )
    options = Options(
        command=args.command,
        email=args.email,
        out=args.out,
        concurrency=args.concurrency,
        max_attempts=args.max_attempts,
        max_jobs=args.max_jobs,
        fresh=args.fresh,
        only=tuple(args.only),
        early_stop=(
            EarlyStop(
                metric=args.stop_metric,
                max_half_width=args.stop_half_width,
                max_noise_se=args.stop_noise_se,
                min_repetitions=args.min_repetitions,
            )
            if args.early_stop
            else None
        ),
    )
    return config, options


def main(argv: list[str] | None = None) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    config, options = parse_args(argv)
    asyncio.run(run_case_study(settings, config, options))
