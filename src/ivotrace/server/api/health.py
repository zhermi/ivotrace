"""Liveness of the server."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ivotrace import __version__

router = APIRouter(tags=["health"])


class Health(BaseModel):
    """The server process is up."""

    status: Literal["ok"] = "ok"
    version: str = Field(description="IvoTrace version of the server.")


@router.get("/health", operation_id="get_health", summary="Is the server running?")
def get_health() -> Health:
    """Answer as long as the process runs; it checks nothing else."""
    return Health(version=__version__)
