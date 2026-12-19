"""Dataset logic: case validation, CSV import, deterministic dev/holdout split, version creation."""

import csv
import enum
import hashlib
import io
import uuid
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Dataset, DatasetCase, DatasetVersion, Split

# `Annotated[str, StringConstraints(...)]` is a reusable, validated string type.
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

REQUIRED_COLUMNS = ("question", "expected_answer", "category")
OPTIONAL_COLUMNS = ("key",)
MAX_CSV_BYTES = 5 * 1024 * 1024

# Who consumes the cases: prompt tuning must never see holdout cases.
CaseUse = Literal["tuning", "evaluation"]


class CaseIn(BaseModel):
    """One evaluation case. `key` is optional; by default it is derived from the question."""

    model_config = ConfigDict(extra="forbid")

    key: Short | None = None
    question: NonBlank
    expected_answer: NonBlank
    category: Short


class VersionMode(enum.StrEnum):
    REPLACE = "replace"  # the new version contains exactly the given cases
    MERGE = "merge"  # given cases replace same-key cases of the latest version; others are appended


class RowError(BaseModel):
    row: int | None  # 1-based CSV record number (header = 1); None for file-level errors
    field: str | None
    message: str


class CsvImportError(Exception):
    def __init__(self, errors: list[RowError]) -> None:
        super().__init__(f"{len(errors)} CSV error(s)")
        self.errors = errors


def question_key(question: str) -> str:
    """A hash of the normalized question (case and whitespace ignored)."""
    normalized = " ".join(question.lower().split())
    return "q-" + hashlib.sha256(normalized.encode()).hexdigest()[:16]


def case_key(case: CaseIn) -> str:
    """Explicit key, or a hash of the normalized question (stable across re-imports)."""
    return case.key or question_key(case.question)


def ensure_unique_keys(cases: list[CaseIn]) -> list[CaseIn]:
    seen: set[str] = set()
    for index, case in enumerate(cases):
        key = case_key(case)
        if key in seen:
            raise ValueError(f"duplicate case key '{key}' at index {index}")
        seen.add(key)
    return cases


# Use as a field type in request bodies: Pydantic runs the check after parsing the list.
UniqueCases = Annotated[list[CaseIn], AfterValidator(ensure_unique_keys)]


def assign_split(dataset_id: uuid.UUID, key: str, holdout_fraction: float) -> Split:
    """Deterministic split: hash(dataset, key) -> [0, 1). Same case, same split in every version."""
    digest = hashlib.sha256(f"{dataset_id}:{key}".encode()).digest()
    bucket = int.from_bytes(digest[:8], "big") / 2**64
    return Split.HOLDOUT if bucket < holdout_fraction else Split.DEV


def parse_csv(data: bytes) -> list[CaseIn]:
    """Validate a whole CSV file; raise `CsvImportError` listing every bad row (all or nothing)."""
    try:
        text = data.decode("utf-8-sig")  # -sig strips the BOM that Excel adds
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except UnicodeDecodeError:
        raise CsvImportError(
            [RowError(row=None, field=None, message="File is not UTF-8")]
        ) from None
    except csv.Error as exc:
        raise CsvImportError([RowError(row=None, field=None, message=str(exc))]) from None

    if not rows:
        raise CsvImportError([RowError(row=None, field=None, message="CSV is empty")])
    header = [name.strip().lower() for name in rows[0]]
    file_errors = [
        RowError(row=1, field=name, message="missing required column")
        for name in REQUIRED_COLUMNS
        if name not in header
    ] + [
        RowError(row=1, field=name, message="unknown column")
        for name in header
        if name not in REQUIRED_COLUMNS + OPTIONAL_COLUMNS
    ]
    if len(set(header)) != len(header):
        file_errors.append(RowError(row=1, field=None, message="duplicate column names"))
    if file_errors:
        raise CsvImportError(file_errors)

    cases: list[CaseIn] = []
    errors: list[RowError] = []
    first_row_of_key: dict[str, int] = {}
    for row, cells in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in cells):
            continue  # skip blank lines
        if len(cells) != len(header):
            message = f"expected {len(header)} columns, got {len(cells)}"
            errors.append(RowError(row=row, field=None, message=message))
            continue
        record = dict(zip(header, cells, strict=True))
        if not record.get("key", "").strip():
            record.pop("key", None)
        try:
            case = CaseIn.model_validate(record)
        except ValidationError as exc:
            errors.extend(
                RowError(row=row, field=".".join(map(str, err["loc"])) or None, message=err["msg"])
                for err in exc.errors()
            )
            continue
        key = case_key(case)
        if key in first_row_of_key:
            message = f"duplicate case key '{key}' (first seen in row {first_row_of_key[key]})"
            errors.append(RowError(row=row, field="key", message=message))
            continue
        first_row_of_key[key] = row
        cases.append(case)

    if errors:
        raise CsvImportError(errors)
    if not cases:
        raise CsvImportError([RowError(row=None, field=None, message="CSV has no data rows")])
    return cases


async def latest_cases(session: AsyncSession, dataset: Dataset) -> list[CaseIn]:
    if dataset.latest_version == 0:
        return []
    version = await get_version(session, dataset, dataset.latest_version)
    rows = await cases_for(session, version, "evaluation") if version else []
    return [
        CaseIn(
            key=row.key,
            question=row.question,
            expected_answer=row.expected_answer,
            category=row.category,
        )
        for row in rows
    ]


async def create_version(
    session: AsyncSession,
    dataset: Dataset,
    cases: Sequence[CaseIn],
    *,
    mode: VersionMode = VersionMode.REPLACE,
    note: str = "",
    user_id: uuid.UUID | None = None,
) -> DatasetVersion:
    """Add a new immutable snapshot (flushed, not committed). Concurrent writers collide on the
    (dataset_id, version) unique constraint (IntegrityError), which callers report as 409.

    The models declare no `relationship()`, so SQLAlchemy does not know that cases depend on their
    version and may INSERT them first in one flush. Flushing each parent before adding its
    children makes the order explicit (Postgres rejects a case whose version row is missing).
    """
    if mode is VersionMode.MERGE:
        # dict keeps insertion order: existing cases first, new keys appended at the end.
        merged = {case_key(case): case for case in await latest_cases(session, dataset)}
        merged.update({case_key(case): case for case in cases})
        cases = list(merged.values())

    await session.flush()  # the dataset row must exist before its version references it
    dataset.latest_version += 1
    version = DatasetVersion(
        id=uuid.uuid4(),
        dataset_id=dataset.id,
        version=dataset.latest_version,
        note=note,
        created_by_id=user_id,
        case_count=len(cases),
        holdout_count=0,
    )
    rows = []
    for position, case in enumerate(cases):
        key = case_key(case)
        rows.append(
            DatasetCase(
                version_id=version.id,
                key=key,
                position=position,
                question=case.question,
                expected_answer=case.expected_answer,
                category=case.category,
                split=assign_split(dataset.id, key, dataset.holdout_fraction),
            )
        )
    version.holdout_count = sum(row.split is Split.HOLDOUT for row in rows)
    session.add(version)
    await session.flush()  # the version row must exist before its cases reference it
    session.add_all(rows)
    await session.flush()
    return version


async def get_version(
    session: AsyncSession, dataset: Dataset, number: int
) -> DatasetVersion | None:
    return await session.scalar(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id, DatasetVersion.version == number
        )
    )


async def cases_for(
    session: AsyncSession,
    version: DatasetVersion,
    use: CaseUse,
    category: str | None = None,
) -> list[DatasetCase]:
    """The single entry point for reading cases: `tuning` never returns holdout cases."""
    query = select(DatasetCase).where(DatasetCase.version_id == version.id)
    if use == "tuning":
        query = query.where(DatasetCase.split == Split.DEV)
    if category is not None:
        query = query.where(DatasetCase.category == category)
    return list(await session.scalars(query.order_by(DatasetCase.position)))
