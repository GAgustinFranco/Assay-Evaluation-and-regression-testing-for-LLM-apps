"""Evaluation runs: one prompt version x one dataset version, executed case by case by the worker.

A `Run` moves through `queued -> running -> completed | failed | cancelled`. Each case produces
one `RunResult`, keyed by an idempotency key so a job that runs twice (retries, re-enqueues,
worker crashes) never stores two results for the same case.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RunStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED})


class RunTarget(enum.StrEnum):
    """What a run evaluates: the prompt sent straight to the model, or the RAG pipeline (T20)."""

    LLM = "llm"  # "no RAG": the rendered prompt goes to the model as-is
    RAG = "rag"  # the rendered prompt is the question for the RAG pipeline over a collection


class ResultStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


def _enum_column[E: enum.StrEnum](enum_cls: type[E], name: str) -> Enum:
    """Store enum values (not member names) as a VARCHAR + CHECK, portable to SQLite."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda cls: [member.value for member in cls],
    )


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Immutable versions: a run always points at exactly the data and text it evaluated.
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_versions.id"))
    prompt_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prompt_versions.id"))
    status: Mapped[RunStatus] = mapped_column(
        _enum_column(RunStatus, "run_status"), default=RunStatus.QUEUED
    )
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(200))
    temperature: Mapped[float] = mapped_column(Float)
    max_tokens: Mapped[int | None] = mapped_column(Integer)
    total_cases: Mapped[int] = mapped_column(Integer)
    # Each case runs `repetitions` times; a run expects total_cases * repetitions results.
    repetitions: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # T27 early stopping: the repetitions originally requested when the run stopped early (then
    # `repetitions` holds the rounds actually executed); None = ran every repetition requested.
    planned_repetitions: Mapped[int | None] = mapped_column(Integer)
    # Snapshot of the deterministic checks used (the dataset's defaults can change later).
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # LLM-as-judge (optional): the rubric version and a judge model distinct from `model`.
    rubric_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rubric_versions.id"))
    judge_provider: Mapped[str | None] = mapped_column(String(32))
    judge_model: Mapped[str | None] = mapped_column(String(200))
    # Target (T20): "llm" or "rag". RAG runs answer over a collection with top-k contexts, the
    # pipeline's retry cap, and may score the RAG metrics selected in `rag_metrics`.
    target: Mapped[RunTarget] = mapped_column(
        _enum_column(RunTarget, "run_target"), default=RunTarget.LLM, server_default="llm"
    )
    rag_collection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rag_collections.id", ondelete="SET NULL")
    )
    rag_k: Mapped[int | None] = mapped_column(Integer)
    rag_max_retries: Mapped[int | None] = mapped_column(Integer)
    # T26: route questions below this top cosine similarity to the bare model; None = no router.
    rag_route_threshold: Mapped[float | None] = mapped_column(Float)
    rag_metrics: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    # Branch/ref that triggered a CI run (e.g. "main"); lets the regression gate find baselines.
    git_ref: Mapped[str | None] = mapped_column(String(200), index=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunResult(Base):
    __tablename__ = "run_results"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_cases.id"))
    # Repetition index 0..run.repetitions-1; part of the idempotency key.
    repetition: Mapped[int] = mapped_column(Integer, default=0)
    # "<run>:<case>:<repetition>": UNIQUE, so a duplicated job fails to insert a second row.
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[ResultStatus] = mapped_column(_enum_column(ResultStatus, "result_status"))
    input: Mapped[str] = mapped_column(Text)  # the rendered prompt actually sent
    output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(200))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    # One {name, type, passed, details} per configured check; empty if generation failed.
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    checks_passed: Mapped[bool | None] = mapped_column(Boolean)  # None: no checks ran
    # Judge verdict. Rubric version and judge model are stored per result, not only on the run,
    # so a result stays self-describing (and could be re-judged later with another rubric).
    rubric_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rubric_versions.id"))
    judge_provider: Mapped[str | None] = mapped_column(String(32))
    judge_model: Mapped[str | None] = mapped_column(String(200))
    judge_score: Mapped[float | None] = mapped_column(Float)  # weighted mean of levels, 0..1
    # One {criterion, level, score, justification} per rubric criterion.
    judge_criteria: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    judge_attempts: Mapped[int] = mapped_column(Integer, default=0)  # 2 = needed a repair retry
    judge_error: Mapped[str | None] = mapped_column(Text)
    # RAG target only: the stored pipeline answer (with its per-node trace) and one
    # {metric, score, reason, error} per selected RAG metric.
    rag_query_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rag_queries.id", ondelete="SET NULL")
    )
    rag_metrics: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
