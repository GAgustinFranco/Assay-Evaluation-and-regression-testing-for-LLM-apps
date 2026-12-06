"""Unit tests for CSV validation and the deterministic dev/holdout split."""

import uuid

import pytest

from app.models import Split
from app.services.datasets import CaseIn, CsvImportError, assign_split, case_key, parse_csv

HEADER = "question,expected_answer,category\n"


def _errors(data: str) -> list[tuple[int | None, str | None, str]]:
    with pytest.raises(CsvImportError) as exc_info:
        parse_csv(data.encode())
    return [(e.row, e.field, e.message) for e in exc_info.value.errors]


def test_parses_valid_csv_with_bom_quotes_and_blank_lines() -> None:
    data = (
        "﻿Question,expected_answer,category,key\n"
        '"What is 2+2, exactly?",4,math,\n'
        "\n"
        '"Multi\nline",yes,misc,custom-1\n'
    )
    cases = parse_csv(data.encode())
    assert [c.question for c in cases] == ["What is 2+2, exactly?", "Multi\nline"]
    assert cases[0].key is None
    assert cases[1].key == "custom-1"


def test_reports_every_bad_row_with_its_number() -> None:
    data = HEADER + "ok?,yes,a\n ,yes,a\nq3,,a\nq4,yes\nok?,again,a\n"
    errors = _errors(data)
    assert (3, "question", "String should have at least 1 character") in errors
    assert (4, "expected_answer", "String should have at least 1 character") in errors
    assert (5, None, "expected 3 columns, got 2") in errors
    assert any(row == 6 and field == "key" and "row 2" in msg for row, field, msg in errors)
    assert len(errors) == 4


def test_rejects_bad_header() -> None:
    errors = _errors("question,answer,category\nq,a,c\n")
    assert (1, "expected_answer", "missing required column") in errors
    assert (1, "answer", "unknown column") in errors


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"", "CSV is empty"), (HEADER.encode(), "CSV has no data rows"), (b"\xff\xfe", "UTF-8")],
)
def test_rejects_unusable_files(data: bytes, message: str) -> None:
    with pytest.raises(CsvImportError) as exc_info:
        parse_csv(data)
    assert message in exc_info.value.errors[0].message


def test_category_length_is_validated() -> None:
    errors = _errors(HEADER + f"q,a,{'x' * 101}\n")
    assert errors[0][:2] == (2, "category")


def test_default_key_ignores_case_and_whitespace() -> None:
    a = CaseIn(question="What  is RAG?", expected_answer="x", category="c")
    b = CaseIn(question="what is rag?", expected_answer="y", category="d")
    assert case_key(a) == case_key(b)


def test_split_is_deterministic_and_respects_fraction() -> None:
    dataset_id = uuid.UUID(int=1)
    keys = [f"case-{i}" for i in range(2000)]
    first = [assign_split(dataset_id, key, 0.2) for key in keys]
    assert first == [assign_split(dataset_id, key, 0.2) for key in keys]
    holdout_share = first.count(Split.HOLDOUT) / len(keys)
    assert 0.17 < holdout_share < 0.23
    assert all(assign_split(dataset_id, key, 0.0) is Split.DEV for key in keys)
