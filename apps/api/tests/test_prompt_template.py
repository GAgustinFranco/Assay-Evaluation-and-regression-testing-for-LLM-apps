"""Template parsing, validation and rendering (pure functions, no DB)."""

import pytest

from app.models import PromptVersion
from app.services.prompts import (
    RenderError,
    TemplateSyntaxError,
    extract_variables,
    render,
    unified_diff,
)


def test_extracts_variables_in_order_without_duplicates() -> None:
    template = "Q: {{question}}\nContext: {{ context }}\nAgain: {{question}}"
    assert extract_variables(template) == ["question", "context"]


def test_single_braces_are_plain_text() -> None:
    template = 'Reply as JSON: {"answer": {"text": "..."}} for {{ question }}'
    assert extract_variables(template) == ["question"]
    assert render(template, {"question": "Why?"}).endswith("for Why?")


@pytest.mark.parametrize(
    "template",
    ["Hi {{ 1name }}", "Hi {{ first name }}", "Hi {{}}", "Hi {{ name", "Hi {{ name\n}}"],
)
def test_malformed_placeholders_are_rejected(template: str) -> None:
    with pytest.raises(TemplateSyntaxError):
        extract_variables(template)


def test_render_substitutes_every_occurrence() -> None:
    text = render("{{a}} and {{ b }} and {{a}}", {"a": "x", "b": "y"})
    assert text == "x and y and x"


def test_render_reports_missing_and_unexpected_variables() -> None:
    with pytest.raises(RenderError) as info:
        render("{{ question }} / {{ context }}", {"question": "q", "contxt": "typo"})
    assert info.value.missing == ["context"]
    assert info.value.unexpected == ["contxt"]
    assert "missing variables: context" in str(info.value)


def test_values_are_not_re_expanded() -> None:
    assert render("{{ a }}", {"a": "{{ b }}"}) == "{{ b }}"


def test_template_without_variables_renders_as_is() -> None:
    assert render("Static prompt", {}) == "Static prompt"


def test_unified_diff_between_versions() -> None:
    old = PromptVersion(version=1, template="Line one\nAnswer {{ q }}")
    new = PromptVersion(version=2, template="Line one\nAnswer briefly: {{ q }}")
    diff = unified_diff(old, new)
    assert diff.splitlines() == [
        "--- v1",
        "+++ v2",
        "@@ -1,2 +1,2 @@",
        " Line one",
        "-Answer {{ q }}",
        "+Answer briefly: {{ q }}",
    ]
    assert unified_diff(old, old) == ""
