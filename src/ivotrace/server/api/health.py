"""Liveness and readiness of the server."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import text

from ivotrace import __version__
from ivotrace.server.api.deps import EngineDep
from ivotrace.server.db.migrate import schema_state
from ivotrace.server.errors import ApiError, ErrorResponse
from ivotrace.server.security.access import Access, require

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


class Health(BaseModel):
    """The server process is up."""

    status: Literal["ok"] = "ok"
    version: str = Field(description="IvoTrace version of the server.")


class Readiness(BaseModel):
    """The server can serve requests."""

    status: Literal["ready"] = "ready"
    database: Literal["ok"] = "ok"
    schema_revision: str = Field(description="Revision of the database schema.")


@router.get(
    "/health",
    operation_id="get_health",
    summary="Is the server running?",
    dependencies=[require(Access.PUBLIC)],
)
def get_health() -> Health:
    """Answer as long as the process runs; it checks nothing else."""
    return Health(version=__version__)


@router.get(
    "/ready",
    operation_id="get_ready",
    summary="Can the server serve requests?",
    dependencies=[require(Access.PUBLIC)],
    responses={503: {"model": ErrorResponse, "description": "Not ready."}},
)
def get_ready(engine: EngineDep) -> Readiness:
    """Check that the database answers and that its schema is up to date."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        state = schema_state(engine)
    except Exception:
        logger.exception("readiness check failed")
        raise ApiError(
            503, "NOT_READY", "the database is not reachable; see the server log"
        ) from None
    if not state.up_to_date:
        raise ApiError(
            503,
            "NOT_READY",
            "the database schema is not up to date",
            {"current": state.current, "expected": state.head},
        )
    return Readiness(schema_revision=state.head)
