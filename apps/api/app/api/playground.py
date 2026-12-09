"""Streaming playground: try a prompt (saved version or ad-hoc text) on a model and watch the
tokens arrive over SSE, with final tokens and estimated cost.

Members only (it spends provider quota); nothing is stored. Input problems (unknown prompt,
bad variables, missing API key) are normal 4xx responses; provider failures after the stream
started arrive as an `error` event (see app/services/playground.py).
"""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.api.deps import ProjectAccess, SessionDep, SettingsDep, not_found, require_project_role
from app.core.config import ProviderName, Settings
from app.models import Prompt, Role
from app.providers.base import Provider
from app.providers.factory import build_provider, default_model
from app.providers.fake import FakeProvider
from app.services import prompts as prompt_service
from app.services.playground import stream_completion

router = APIRouter(prefix="/projects/{project_id}/playground", tags=["playground"])

ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]

# The fake provider answers instantly; pacing its words lets the offline demo visibly stream.
FAKE_CHUNK_DELAY_S = 0.04

ProviderFactory = Callable[[ProviderName, str], Provider]


def get_provider_factory(settings: SettingsDep) -> ProviderFactory:
    """Builds the playground's provider. A dependency, so tests can override it."""

    def build(name: ProviderName, model: str) -> Provider:
        if name == "fake":
            return FakeProvider(model=model, chunk_delay_s=FAKE_CHUNK_DELAY_S)
        return build_provider(name, settings, model=model)

    return build


ProviderFactoryDep = Annotated[ProviderFactory, Depends(get_provider_factory)]


class PlaygroundRequest(BaseModel):
    # Either a saved prompt (latest version unless `prompt_version`) or an ad-hoc `template`.
    prompt_id: uuid.UUID | None = None
    prompt_version: int | None = Field(default=None, ge=1)
    template: str | None = Field(default=None, min_length=1, max_length=50_000)
    variables: dict[str, str] = Field(default_factory=dict)
    system: str | None = Field(default=None, max_length=10_000)
    provider: ProviderName | None = None  # default: LLM_PROVIDER
    model: str | None = Field(default=None, min_length=1, max_length=200)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)

    @model_validator(mode="after")
    def _one_prompt_source(self) -> "PlaygroundRequest":
        if (self.prompt_id is None) == (self.template is None):
            raise ValueError("give exactly one of prompt_id or template")
        if self.prompt_version is not None and self.prompt_id is None:
            raise ValueError("prompt_version needs prompt_id")
        return self


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


async def _template(session: SessionDep, access: ProjectAccess, body: PlaygroundRequest) -> str:
    if body.template is not None:
        return body.template
    prompt = await session.get(Prompt, body.prompt_id)
    if prompt is None or prompt.project_id != access.project.id or prompt.archived_at:
        raise not_found("Prompt")
    version = await prompt_service.get_version(
        session, prompt, body.prompt_version or prompt.latest_version
    )
    if version is None:
        raise not_found("Prompt version")
    return version.template


def _provider(factory: ProviderFactory, settings: Settings, body: PlaygroundRequest) -> Provider:
    name = body.provider or settings.llm_provider
    try:
        return factory(name, body.model or default_model(name, settings))
    except ValueError as exc:  # e.g. GEMINI_API_KEY missing
        raise _unprocessable(str(exc)) from exc


@router.post(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "SSE stream: `token` events, then one `done` or `error` event.",
            "content": {"text/event-stream": {}},
        }
    },
)
async def stream_playground(
    body: PlaygroundRequest,
    access: ProjectMember,
    session: SessionDep,
    settings: SettingsDep,
    factory: ProviderFactoryDep,
) -> StreamingResponse:
    template = await _template(session, access, body)
    try:
        text = prompt_service.render(template, body.variables)
    except ValueError as exc:  # TemplateSyntaxError / RenderError
        raise _unprocessable(str(exc)) from exc
    provider = _provider(factory, settings, body)
    return StreamingResponse(
        stream_completion(
            provider,
            text,
            system=body.system or None,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
        ),
        media_type="text/event-stream",
        # no-cache: never store the stream; X-Accel-Buffering: tell nginx-like proxies not to
        # buffer it, or tokens would arrive all at once at the end.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
