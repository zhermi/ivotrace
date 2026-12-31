"""Parameters and documented error responses shared by the routers."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Query

from ivotrace.server.api.schemas.common import MAX_LIMIT
from ivotrace.server.errors import ErrorResponse, service_status
from ivotrace.server.services.errors import ServiceError

Responses = dict[int | str, dict[str, Any]]

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Number of items per page.")]
Cursor = Annotated[str | None, Query(description="next_cursor of the previous page.")]

VALIDATION: Responses = {422: {"model": ErrorResponse, "description": "VALIDATION_ERROR"}}
"""Documented on every domain router: the request body or parameters are invalid."""


def documented_as_json(*errors: type[ServiceError]) -> Responses:
    """Like :func:`documented`, for routes whose success is not JSON (errors still are).

    FastAPI documents a route's other responses with the route's media type;
    this spells out that errors, validation included, are JSON.
    """
    schema = {"$ref": "#/components/schemas/ErrorResponse"}
    return {
        status: {
            "description": response["description"],
            "content": {"application/json": {"schema": schema}},
        }
        for status, response in {**VALIDATION, **documented(*errors)}.items()
    }


def documented(*errors: type[ServiceError]) -> Responses:
    """OpenAPI responses of a route that may raise ``errors``, grouped by status code."""
    codes: dict[int, list[str]] = {}
    for error in errors:
        codes.setdefault(service_status(error), []).append(error.code)
    return {
        status: {"model": ErrorResponse, "description": ", ".join(sorted(set(names)))}
        for status, names in sorted(codes.items())
    }
