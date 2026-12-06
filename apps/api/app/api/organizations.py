"""Organizations, their members and their projects. All routes are tenant-scoped by `org_id`."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.auth import Email
from app.api.deps import CurrentUser, SessionDep, not_found, require_org_role
from app.models import Membership, Organization, Project, Role, User

router = APIRouter(prefix="/organizations", tags=["organizations"])

# Each alias both authorizes the caller and hands the endpoint their membership.
OrgViewer = Annotated[Membership, Depends(require_org_role(Role.VIEWER))]
OrgMember = Annotated[Membership, Depends(require_org_role(Role.MEMBER))]
OrgOwner = Annotated[Membership, Depends(require_org_role(Role.OWNER))]


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role


class MemberAdd(BaseModel):
    email: Email
    role: Role = Role.MEMBER


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: Role


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProjectOut(BaseModel):
    # from_attributes lets Pydantic read fields straight off an ORM object.
    model_config = {"from_attributes": True}

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate, user: CurrentUser, session: SessionDep
) -> OrganizationOut:
    organization = Organization(name=body.name)
    session.add(organization)
    await session.flush()  # INSERT now so the Python-side uuid4 default fills organization.id
    session.add(Membership(user_id=user.id, organization_id=organization.id, role=Role.OWNER))
    await session.commit()
    return OrganizationOut(id=organization.id, name=organization.name, role=Role.OWNER)


@router.get("/{org_id}/members", response_model=list[MemberOut])
async def list_members(org_id: uuid.UUID, _: OrgViewer, session: SessionDep) -> list[MemberOut]:
    rows = await session.execute(
        select(User.id, User.email, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.organization_id == org_id)
        .order_by(User.email)
    )
    return [MemberOut(user_id=uid, email=email, role=role) for uid, email, role in rows]


@router.post("/{org_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    org_id: uuid.UUID, body: MemberAdd, _: OrgOwner, session: SessionDep
) -> MemberOut:
    """Owners add an already-registered user to the organization with a role."""
    user = await session.scalar(select(User).where(User.email == body.email))
    if user is None:
        raise not_found("User")
    existing = await session.scalar(
        select(Membership.id).where(
            Membership.user_id == user.id, Membership.organization_id == org_id
        )
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="User is already a member")
    session.add(Membership(user_id=user.id, organization_id=org_id, role=body.role))
    await session.commit()
    return MemberOut(user_id=user.id, email=user.email, role=body.role)


@router.get("/{org_id}/projects", response_model=list[ProjectOut])
async def list_projects(org_id: uuid.UUID, _: OrgViewer, session: SessionDep) -> list[Project]:
    result = await session.scalars(
        select(Project).where(Project.organization_id == org_id).order_by(Project.name)
    )
    return list(result)


@router.post("/{org_id}/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    org_id: uuid.UUID, body: ProjectCreate, _: OrgMember, session: SessionDep
) -> Project:
    duplicate = await session.scalar(
        select(Project.id).where(Project.organization_id == org_id, Project.name == body.name)
    )
    if duplicate:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Project name already exists")
    project = Project(organization_id=org_id, name=body.name)
    session.add(project)
    await session.commit()
    return project
