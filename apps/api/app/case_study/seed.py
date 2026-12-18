"""Idempotent seed: project, dataset, prompts, rubric versions and the RAG knowledge base.

Every step looks for what an earlier seed created and only adds what is missing or changed (a new
immutable version), so the command can be re-run safely, e.g. after a crash or on another day.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.case_study.data import (
    KB_DOCUMENTS,
    PROMPTS,
    RUBRIC_V1,
    RUBRIC_V2,
    RUBRIC_V2_NOTE,
)
from app.models import (
    Dataset,
    DatasetVersion,
    Membership,
    Project,
    Prompt,
    PromptVersion,
    RagCollection,
    RagDocument,
    Role,
    Rubric,
    RubricVersion,
    User,
)
from app.providers.base import Provider
from app.rag.chunking import ChunkingStrategy
from app.rag.store import content_hash, embedding_model, ingest_document
from app.services import datasets as dataset_service
from app.services import prompts as prompt_service
from app.services import rubrics as rubric_service
from app.services.datasets import CaseIn
from app.services.rubrics import Criterion, dump_criteria

RUBRIC_NAME = "case-study-judge"
CASE_STUDY_DESCRIPTION = (
    "Case study: support questions about Larkspur Cycles (a fictional company, answerable only "
    "from its knowledge base) and general-knowledge questions."
)
# Starts empty; the dataset page samples the RAG runs' stored traces into it (online eval).
SAMPLES_DATASET = "Production samples"
SAMPLES_DESCRIPTION = (
    "Online eval: cases sampled from stored RAG traces. Their expected answers are production "
    "answers, i.e. candidate references to review before trusting them."
)


class SeedError(RuntimeError):
    """The seed cannot proceed (e.g. unknown user); the message tells the owner what to do."""


@dataclass
class Seeded:
    user: User
    project: Project
    dataset_version: DatasetVersion
    prompt_versions: dict[str, PromptVersion]
    rubric: Rubric
    rubric_versions: dict[str, RubricVersion]  # "v1" / "v2" -> the stored version
    collection: RagCollection


async def _project(session: AsyncSession, email: str, name: str) -> tuple[User, Project]:
    user = await session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise SeedError(f"no user {email!r}: register it in the web app (or POST /auth/register)")
    membership = await session.scalar(
        select(Membership)
        .where(Membership.user_id == user.id, Membership.role.in_([Role.MEMBER, Role.OWNER]))
        .order_by(Membership.id)
    )
    if membership is None:
        raise SeedError(f"{email} is not a member of any organization")
    project = await session.scalar(
        select(Project).where(
            Project.organization_id == membership.organization_id, Project.name == name
        )
    )
    if project is None:
        project = Project(organization_id=membership.organization_id, name=name)
        session.add(project)
        await session.flush()
    return user, project


def _same_cases(stored: Sequence[CaseIn], wanted: Sequence[CaseIn]) -> bool:
    return [c.model_dump() for c in stored] == [c.model_dump() for c in wanted]


async def _dataset(
    session: AsyncSession,
    project: Project,
    name: str,
    cases: Sequence[CaseIn],
    user: User,
    *,
    description: str = CASE_STUDY_DESCRIPTION,
) -> DatasetVersion:
    dataset = await session.scalar(
        select(Dataset).where(Dataset.project_id == project.id, Dataset.name == name)
    )
    if dataset is None:
        dataset = Dataset(
            project_id=project.id,
            name=name,
            description=description,
            holdout_fraction=0.0,  # every case is evaluated; no prompt is tuned on this data
            latest_version=0,
            checks=[],
        )
        session.add(dataset)
    elif _same_cases(await dataset_service.latest_cases(session, dataset), cases):
        version = await dataset_service.get_version(session, dataset, dataset.latest_version)
        if version is not None:
            return version
    return await dataset_service.create_version(
        session, dataset, cases, note="case study seed", user_id=user.id
    )


async def _prompt(
    session: AsyncSession, project: Project, name: str, template: str, user: User
) -> PromptVersion:
    prompt = await session.scalar(
        select(Prompt).where(Prompt.project_id == project.id, Prompt.name == name)
    )
    if prompt is None:
        prompt = Prompt(project_id=project.id, name=name, latest_version=0)
        session.add(prompt)
        await session.flush()
    else:
        latest = await prompt_service.get_version(session, prompt, prompt.latest_version)
        if latest is not None and latest.template == template:
            return latest
    version = prompt_service.create_version(
        session, prompt, template, note="case study seed", user_id=user.id
    )
    await session.flush()
    return version


async def _rubric(
    session: AsyncSession, project: Project, user: User
) -> tuple[Rubric, dict[str, RubricVersion]]:
    rubric = await session.scalar(
        select(Rubric).where(Rubric.project_id == project.id, Rubric.name == RUBRIC_NAME)
    )
    if rubric is None:
        rubric = Rubric(
            project_id=project.id,
            name=RUBRIC_NAME,
            description="Judge rubric of the case study (v1 platform default, v2 refined).",
            latest_version=0,
        )
        session.add(rubric)
        await session.flush()
    stored = list(
        await session.scalars(select(RubricVersion).where(RubricVersion.rubric_id == rubric.id))
    )
    wanted: dict[str, tuple[tuple[Criterion, ...], str]] = {
        "v1": (RUBRIC_V1, "Platform default criteria."),
        "v2": (RUBRIC_V2, RUBRIC_V2_NOTE),
    }
    versions: dict[str, RubricVersion] = {}
    for key, (criteria, note) in wanted.items():
        dumped = dump_criteria(criteria)
        match = next((v for v in stored if v.criteria == dumped), None)
        if match is None:
            match = rubric_service.create_version(
                session, rubric, criteria, note=note, user_id=user.id
            )
            await session.flush()
        versions[key] = match
    return rubric, versions


async def _collection(session: AsyncSession, project: Project, embedder: Provider) -> RagCollection:
    """One collection per embedding model (a collection pins the model of its vectors)."""
    model = embedding_model(embedder)
    name = f"larkspur-kb ({embedder.name}/{model})"
    collection = await session.scalar(
        select(RagCollection).where(
            RagCollection.project_id == project.id, RagCollection.name == name
        )
    )
    if collection is None:
        collection = RagCollection(
            project_id=project.id,
            name=name,
            description="Knowledge base of the fictional company Larkspur Cycles.",
            chunking=ChunkingStrategy.RECURSIVE.value,
            chunk_size=800,
            chunk_overlap=0,
            embedding_provider=embedder.name,
            embedding_model=model,
        )
        session.add(collection)
        await session.flush()
    hashes = set(
        await session.scalars(
            select(RagDocument.content_sha256).where(RagDocument.collection_id == collection.id)
        )
    )
    for title, content in KB_DOCUMENTS:
        if content_hash(content) not in hashes:
            await ingest_document(session, collection, title, content, embedder)
    return collection


async def seed(
    session: AsyncSession,
    *,
    email: str,
    project_name: str,
    dataset_name: str,
    cases: Sequence[CaseIn],
    embedder: Provider,
) -> Seeded:
    """Create whatever is missing and commit."""
    user, project = await _project(session, email, project_name)
    dataset_version = await _dataset(session, project, dataset_name, cases, user)
    samples = await session.scalar(
        select(Dataset).where(Dataset.project_id == project.id, Dataset.name == SAMPLES_DATASET)
    )
    if samples is None:  # created once; sampled cases added later are never reset
        await _dataset(session, project, SAMPLES_DATASET, [], user, description=SAMPLES_DESCRIPTION)
    prompt_versions = {
        key: await _prompt(session, project, f"case-study-{key}", template, user)
        for key, template in PROMPTS.items()
    }
    rubric, rubric_versions = await _rubric(session, project, user)
    collection = await _collection(session, project, embedder)
    await session.commit()
    return Seeded(
        user=user,
        project=project,
        dataset_version=dataset_version,
        prompt_versions=prompt_versions,
        rubric=rubric,
        rubric_versions=rubric_versions,
        collection=collection,
    )
