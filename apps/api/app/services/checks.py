"""Deterministic checks: cheap, exact assertions on a model's output, run right after generation.

Each check type is a Pydantic model with a `type` literal. `CheckSpec` is a *discriminated union*:
Pydantic reads `type` and validates against the matching model only, so a bad config (unknown
type, invalid regex or JSON Schema, min > max) is rejected by the API with 422 instead of failing
later inside the worker. Evaluating never raises: a check that cannot run fails with details.
"""

import json
import re
from collections.abc import Sequence
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, best_match
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

MAX_CHECKS = 20
MAX_DETAILS = 500
# ```json ... ``` (language tag optional): models often wrap JSON in a Markdown fence.
_CODE_FENCE = re.compile(r"\A```[A-Za-z]*[ \t]*\n(.*?)\n?```\Z", re.DOTALL)


class _Check(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str | None = Field(default=None, max_length=100, description="Default: the type.")

    @property
    def label(self) -> str:
        return self.name or str(getattr(self, "type", "check"))

    def evaluate(self, output: str) -> tuple[bool, str]:  # pragma: no cover - overridden
        raise NotImplementedError


class JsonCheck(_Check):
    """Output parses as JSON and, if `json_schema` is set, validates against it."""

    type: Literal["json"] = "json"
    json_schema: dict[str, Any] | None = Field(default=None, description="JSON Schema 2020-12.")
    strip_code_fence: bool = Field(default=False, description="Accept a ```json fenced block.")

    @field_validator("json_schema")
    @classmethod
    def _valid_schema(cls, schema: dict[str, Any] | None) -> dict[str, Any] | None:
        if schema is not None:
            try:
                Draft202012Validator.check_schema(schema)
            except SchemaError as exc:
                raise ValueError(f"invalid JSON Schema: {exc.message}") from None
        return schema

    def evaluate(self, output: str) -> tuple[bool, str]:
        text = output.strip()
        if self.strip_code_fence and (fence := _CODE_FENCE.match(text)):
            text = fence.group(1)
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            return False, f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        if self.json_schema is None:
            return True, "valid JSON"
        # best_match picks the most relevant error when several schema rules fail.
        error = best_match(Draft202012Validator(self.json_schema).iter_errors(value))
        if error is None:
            return True, "valid JSON matching the schema"
        return False, f"schema violation at {error.json_path}: {error.message}"


class _TextCheck(_Check):
    value: str = Field(min_length=1, max_length=1000)
    case_sensitive: bool = False

    def _find(self, output: str) -> int:
        if self.case_sensitive:
            return output.find(self.value)
        # casefold() is a stronger lower(): it also matches e.g. German "ß" with "ss".
        return output.casefold().find(self.value.casefold())


class ContainsCheck(_TextCheck):
    type: Literal["contains"] = "contains"

    def evaluate(self, output: str) -> tuple[bool, str]:
        index = self._find(output)
        if index < 0:
            return False, f"{self.value!r} not found"
        return True, f"{self.value!r} found at index {index}"


class NotContainsCheck(_TextCheck):
    type: Literal["not_contains"] = "not_contains"

    def evaluate(self, output: str) -> tuple[bool, str]:
        index = self._find(output)
        if index >= 0:
            return False, f"{self.value!r} found at index {index}"
        return True, f"{self.value!r} absent"


class LengthCheck(_Check):
    """Bounds are inclusive; `words` counts whitespace-separated tokens."""

    type: Literal["length"] = "length"
    unit: Literal["chars", "words"] = "chars"
    min: int | None = Field(default=None, ge=0)
    max: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _bounds(self) -> "LengthCheck":
        if self.min is None and self.max is None:
            raise ValueError("set min, max or both")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min must be <= max")
        return self

    def evaluate(self, output: str) -> tuple[bool, str]:
        size = len(output) if self.unit == "chars" else len(output.split())
        too_short = self.min is not None and size < self.min
        too_long = self.max is not None and size > self.max
        bounds = f"[{'' if self.min is None else self.min}, {'' if self.max is None else self.max}]"
        return not (too_short or too_long), f"{size} {self.unit}, allowed {bounds}"


class RegexCheck(_Check):
    """`search` passes if the pattern matches anywhere; `fullmatch` needs the whole output."""

    type: Literal["regex"] = "regex"
    pattern: str = Field(min_length=1, max_length=500)
    mode: Literal["search", "fullmatch"] = "search"
    ignore_case: bool = False

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, pattern: str) -> str:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"invalid regex: {exc}") from None
        return pattern

    def evaluate(self, output: str) -> tuple[bool, str]:
        regex = re.compile(self.pattern, re.IGNORECASE if self.ignore_case else 0)
        match = regex.search(output) if self.mode == "search" else regex.fullmatch(output)
        if match is None:
            return False, f"no {self.mode} match for /{self.pattern}/"
        return True, f"matched {match.group(0)[:100]!r} at index {match.start()}"


CheckSpec = Annotated[
    JsonCheck | ContainsCheck | NotContainsCheck | LengthCheck | RegexCheck,
    Field(discriminator="type"),
]
CheckList = Annotated[list[CheckSpec], Field(max_length=MAX_CHECKS)]
_check_list: TypeAdapter[list[CheckSpec]] = TypeAdapter(CheckList)


class CheckResult(BaseModel):
    name: str
    type: str
    passed: bool
    details: str


def parse_checks(data: Sequence[dict[str, Any]]) -> list[CheckSpec]:
    """Stored JSON config -> check models (raises pydantic.ValidationError if invalid)."""
    return _check_list.validate_python(list(data))


def dump_checks(checks: Sequence[CheckSpec]) -> list[dict[str, Any]]:
    """Check models -> plain JSON for a database column."""
    return [check.model_dump(mode="json") for check in checks]


def run_checks(output: str, checks: Sequence[CheckSpec]) -> list[CheckResult]:
    results = []
    for check in checks:
        try:
            passed, details = check.evaluate(output)
        except Exception as exc:  # e.g. RecursionError on a pathological schema
            passed, details = False, f"check error: {type(exc).__name__}: {exc}"
        results.append(
            CheckResult(
                name=check.label, type=check.type, passed=passed, details=details[:MAX_DETAILS]
            )
        )
    return results


def all_passed(results: Sequence[CheckResult]) -> bool | None:
    """True/False for the case as a whole; None when no checks were configured."""
    return all(result.passed for result in results) if results else None
