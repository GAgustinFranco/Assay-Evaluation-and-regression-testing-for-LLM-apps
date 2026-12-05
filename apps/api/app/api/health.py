"""Health endpoint: process liveness plus database reachability."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

from app.db.session import ping_database

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    version: str


async def database_is_up(request: Request) -> bool:
    """Dependency so tests can override the DB check without a real database."""
    return await ping_database(request.app.state.engine)


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request,
    response: Response,
    db_up: Annotated[bool, Depends(database_is_up)],
) -> HealthResponse:
    """200 when the database answers; 503 (status `degraded`) when it does not."""
    if not db_up:
        logger.warning("health check: database unavailable")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if db_up else "degraded",
        database="ok" if db_up else "unavailable",
        version=request.app.version,
    )
