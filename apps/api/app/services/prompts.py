"""Prompt logic: `{{ variable }}` templates (parse, validate, render), version creation and diffs.

Syntax: `{{ name }}` where `name` is an identifier (`[A-Za-z_][A-Za-z0-9_]*`). Single braces are
plain text, so JSON examples inside a prompt need no escaping. We use a tiny regex engine instead
of Jinja: prompts are data written by users, and a full template language could execute logic.
"""

import difflib
import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Prompt, PromptVersion

# Non-greedy `.*?` stops at the first `}}`; without re.DOTALL a placeholder can't span lines.
_PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class TemplateSyntaxError(ValueError):
    """The template contains a malformed placeholder."""


class RenderError(ValueError):
    """Variables passed to `render` don't match the ones the template declares."""

    def __init__(self, missing: list[str], unexpected: list[str]) -> None:
        parts = []
        if missing:
            parts.append(f"missing variables: {', '.join(missing)}")
        if unexpected:
            parts.append(f"unexpected variables: {', '.join(unexpected)}")
        super().__init__("; ".join(parts))
        self.missing = missing
        self.unexpected = unexpected


def extract_variables(template: str) -> list[str]:
    """Variable names in order of first appearance; raise `TemplateSyntaxError` if malformed."""
    names: list[str] = []
    for match in _PLACEHOLDER.finditer(template):
        name = match.group(1).strip()
        if not _IDENTIFIER.fullmatch(name):
            raise TemplateSyntaxError(f"invalid placeholder '{match.group(0)}'")
        if name not in names:
            names.append(name)
    if "{{" in _PLACEHOLDER.sub("", template):
        raise TemplateSyntaxError("unclosed '{{' (placeholders must fit on one line)")
    return names


def render(template: str, variables: dict[str, str]) -> str:
    """Substitute every placeholder. Missing *and* unexpected variables are errors (catches typos).

    `re.sub` makes a single pass, so a value containing `{{ x }}` is inserted literally and never
    re-expanded (no template injection through variable values).
    """
    declared = extract_variables(template)
    missing = [name for name in declared if name not in variables]
    unexpected = sorted(set(variables) - set(declared))
    if missing or unexpected:
        raise RenderError(missing, unexpected)
    return _PLACEHOLDER.sub(lambda match: variables[match.group(1).strip()], template)


def unified_diff(old: PromptVersion, new: PromptVersion) -> str:
    """Line-based unified diff (`git diff` style) between two versions' templates."""
    lines = difflib.unified_diff(
        old.template.splitlines(keepends=True),
        new.template.splitlines(keepends=True),
        fromfile=f"v{old.version}",
        tofile=f"v{new.version}",
    )
    # A final line without "\n" would glue onto the next diff line; normalize every line.
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


def create_version(
    session: AsyncSession,
    prompt: Prompt,
    template: str,
    *,
    note: str = "",
    user_id: uuid.UUID | None = None,
) -> PromptVersion:
    """Add a new immutable version (not committed). Raises `TemplateSyntaxError`. Concurrent
    writers collide on the (prompt_id, version) unique constraint, which callers report as 409."""
    variables = extract_variables(template)
    prompt.latest_version += 1
    version = PromptVersion(
        id=uuid.uuid4(),
        prompt_id=prompt.id,
        version=prompt.latest_version,
        template=template,
        variables=variables,
        note=note,
        created_by_id=user_id,
    )
    session.add(version)
    return version


async def get_version(session: AsyncSession, prompt: Prompt, number: int) -> PromptVersion | None:
    return await session.scalar(
        select(PromptVersion).where(
            PromptVersion.prompt_id == prompt.id, PromptVersion.version == number
        )
    )
