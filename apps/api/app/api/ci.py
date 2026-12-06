"""Endpoints for the CLI / GitHub Action, authenticated with a project API key."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import ApiKeyProject

router = APIRouter(prefix="/ci", tags=["ci"])


class CiWhoAmI(BaseModel):
    project_id: uuid.UUID
    organization_id: uuid.UUID
    project_name: str


@router.get("/whoami", response_model=CiWhoAmI)
async def whoami(project: ApiKeyProject) -> CiWhoAmI:
    """Lets the CLI verify its key and discover which project it is bound to."""
    return CiWhoAmI(
        project_id=project.id, organization_id=project.organization_id, project_name=project.name
    )
