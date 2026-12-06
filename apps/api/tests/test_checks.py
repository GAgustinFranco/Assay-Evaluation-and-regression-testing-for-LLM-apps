"""Deterministic checks: each type, its edge cases, config validation and the runner."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.services.checks import (
    CheckSpec,
    ContainsCheck,
    JsonCheck,
    LengthCheck,
    NotContainsCheck,
    RegexCheck,
    all_passed,
    dump_checks,
    parse_checks,
    run_checks,
)

PERSON = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "age": {"type": "integer", "minimum": 0}},
    "required": ["name", "age"],
}


def _evaluate(spec: dict[str, Any], output: str) -> tuple[bool, str]:
    (check,) = parse_checks([spec])
    return check.evaluate(output)


@pytest.mark.parametrize(
    ("output", "passed"),
    [
        ('{"a": 1}', True),
        ("  [1, 2]\n", True),  # surrounding whitespace is fine
        ('"just a string"', True),  # any JSON value, not only objects
        ("", False),
        ("{'a': 1}", False),  # single quotes are not JSON
        ('{"a": 1,}', False),  # trailing comma
        ('```json\n{"a": 1}\n```', False),  # fences rejected unless strip_code_fence
    ],
)
def test_json_validity(output: str, passed: bool) -> None:
    assert _evaluate({"type": "json"}, output)[0] is passed


def test_json_error_details_point_at_the_problem() -> None:
    passed, details = _evaluate({"type": "json"}, '{"a": }')
    assert not passed and "line 1, column 7" in details


def test_json_code_fence_is_optional() -> None:
    spec = {"type": "json", "strip_code_fence": True}
    assert _evaluate(spec, '```json\n{"a": 1}\n```')[0]
    assert _evaluate(spec, '```\n{"a": 1}```')[0]
    assert _evaluate(spec, '{"a": 1}')[0]  # unfenced output still passes
    assert not _evaluate(spec, 'Sure! ```json\n{"a": 1}\n```')[0]  # text outside the fence


def test_json_schema_validation() -> None:
    spec = {"type": "json", "json_schema": PERSON}
    assert _evaluate(spec, '{"name": "Ada", "age": 36}') == (True, "valid JSON matching the schema")
    passed, details = _evaluate(spec, '{"name": "Ada", "age": -1}')
    assert not passed and "$.age" in details and "minimum" in details
    passed, details = _evaluate(spec, '{"name": "Ada"}')
    assert not passed and "'age' is a required property" in details


def test_contains_and_not_contains() -> None:
    assert _evaluate({"type": "contains", "value": "paris"}, "It is Paris.") == (
        True,
        "'paris' found at index 6",
    )
    assert not _evaluate({"type": "contains", "value": "paris", "case_sensitive": True}, "Paris")[0]
    assert not _evaluate({"type": "contains", "value": "Rome"}, "")[0]
    assert _evaluate({"type": "contains", "value": "STRASSE"}, "Hauptstraße")[0]  # casefold
    assert _evaluate({"type": "not_contains", "value": "as an AI"}, "The answer is 4")[0]
    passed, details = _evaluate({"type": "not_contains", "value": "as an ai"}, "As an AI, I...")
    assert not passed and details == "'as an ai' found at index 0"


@pytest.mark.parametrize(
    ("spec", "output", "passed"),
    [
        ({"min": 3}, "abc", True),  # bounds are inclusive
        ({"min": 3}, "ab", False),
        ({"max": 3}, "abcd", False),
        ({"max": 0}, "", True),
        ({"min": 1, "max": 2, "unit": "words"}, "  two   words \n", True),
        ({"min": 1, "unit": "words"}, "   ", False),  # whitespace only = zero words
        ({"max": 2}, "ñü", True),  # counts characters, not bytes
    ],
)
def test_length(spec: dict[str, Any], output: str, passed: bool) -> None:
    assert _evaluate({"type": "length", **spec}, output)[0] is passed


def test_length_details() -> None:
    assert _evaluate({"type": "length", "max": 2, "unit": "words"}, "one two three") == (
        False,
        "3 words, allowed [, 2]",
    )


def test_regex_modes_and_flags() -> None:
    assert _evaluate({"type": "regex", "pattern": r"\d{4}"}, "Year 1969!") == (
        True,
        "matched '1969' at index 5",
    )
    assert not _evaluate({"type": "regex", "pattern": r"\d{4}", "mode": "fullmatch"}, "Year 1969")[
        0
    ]
    assert _evaluate({"type": "regex", "pattern": r"(yes|no)", "mode": "fullmatch"}, "no")[0]
    assert not _evaluate({"type": "regex", "pattern": "^yes$"}, "YES")[0]
    assert _evaluate({"type": "regex", "pattern": "^yes$", "ignore_case": True}, "YES")[0]
    assert _evaluate({"type": "regex", "pattern": "^$"}, "")[0]


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ({"type": "nope"}, "does not match any of the expected tags"),
        ({"type": "regex", "pattern": "("}, "invalid regex"),
        ({"type": "json", "json_schema": {"type": "banana"}}, "invalid JSON Schema"),
        ({"type": "length"}, "set min, max or both"),
        ({"type": "length", "min": 5, "max": 1}, "min must be <= max"),
        ({"type": "length", "min": -1}, "greater than or equal to 0"),
        ({"type": "contains", "value": ""}, "at least 1 character"),
        ({"type": "contains", "value": "x", "typo": 1}, "Extra inputs are not permitted"),
    ],
)
def test_invalid_configs_are_rejected(spec: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        parse_checks([spec])


def test_too_many_checks_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_checks([{"type": "contains", "value": "x"}] * 21)


def test_config_roundtrips_through_json() -> None:
    checks: list[CheckSpec] = [
        JsonCheck(json_schema=PERSON),
        ContainsCheck(value="a", name="mentions a"),
        NotContainsCheck(value="b"),
        LengthCheck(max=10),
        RegexCheck(pattern="x+", mode="fullmatch"),
    ]
    assert parse_checks(dump_checks(checks)) == checks


def test_run_checks_reports_each_check_and_overall_result() -> None:
    checks = parse_checks(
        [
            {"type": "contains", "value": "4", "name": "has answer"},
            {"type": "length", "max": 5},
        ]
    )
    results = run_checks("It is 4", checks)
    assert [(r.name, r.type, r.passed) for r in results] == [
        ("has answer", "contains", True),
        ("length", "length", False),
    ]
    assert all_passed(results) is False
    assert all_passed(run_checks("4", checks)) is True
    assert all_passed([]) is None


def test_a_crashing_check_fails_instead_of_raising() -> None:
    class Boom(ContainsCheck):
        def evaluate(self, output: str) -> tuple[bool, str]:
            raise RuntimeError("kaboom")

    (result,) = run_checks("x", [Boom(value="x")])
    assert not result.passed and result.details == "check error: RuntimeError: kaboom"
