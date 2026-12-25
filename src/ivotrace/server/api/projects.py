"""Projects API."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Response

from ivotrace.server.api.deps import SessionDep
from ivotrace.server.api.schemas.common import DEFAULT_LIMIT, MAX_LIMIT
from ivotrace.server.api.schemas.projects import (
    ProjectCreate,
    ProjectOut,
    ProjectPage,
    ProjectUpdate,
)
from ivotrace.server.errors import ApiError, ErrorResponse
from ivotrace.server.security.access import Access, require
from ivotrace.server.services import projects
from ivotrace.server.services.pagination import InvalidCursorError

_INVALID: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "VALIDATION_ERROR"}
}
router = APIRouter(prefix="/projects", tags=["projects"], responses=_INVALID)

_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "PROJECT_NOT_FOUND"}
}
_NAME_TAKEN: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "PROJECT_NAME_TAKEN"}
}

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Number of items per page.")]
Cursor = Annotated[str | None, Query(description="next_cursor of the previous page.")]


def _not_found(exc: projects.ProjectNotFoundError) -> ApiError:
    return ApiError(404, "PROJECT_NOT_FOUND", str(exc), {"project_id": exc.project_id})


def _name_taken(exc: projects.ProjectNameTakenError) -> ApiError:
    return ApiError(409, "PROJECT_NAME_TAKEN", str(exc), {"name": exc.name})


@router.get(
    "",
    operation_id="list_projects",
    summary="List projects",
    dependencies=[require(Access.LOCAL)],
    responses={400: {"model": ErrorResponse, "description": "INVALID_CURSOR"}},
)
def list_projects(
    session: SessionDep, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
) -> ProjectPage:
    """Projects, oldest first, one page at a time."""
    try:
        items, next_cursor = projects.list_projects(session, limit=limit, cursor=cursor)
    except InvalidCursorError as exc:
        raise ApiError(400, "INVALID_CURSOR", str(exc)) from None
    return ProjectPage(items=[ProjectOut.model_validate(p) for p in items], next_cursor=next_cursor)


@router.post(
    "",
    operation_id="create_project",
    summary="Create a project",
    status_code=201,
    dependencies=[require(Access.LOCAL)],
    responses=_NAME_TAKEN,
)
def create_project(body: ProjectCreate, session: SessionDep) -> ProjectOut:
    """Create a project; its name must be unique."""
    try:
        project = projects.create_project(
            session, body.name, body.description, body.default_dialect
        )
    except projects.ProjectNameTakenError as exc:
        raise _name_taken(exc) from None
    return ProjectOut.model_validate(project)


@router.get(
    "/{project_id}",
    operation_id="get_project",
    summary="Get a project",
    dependencies=[require(Access.LOCAL)],
    responses=_NOT_FOUND,
)
def get_project(project_id: str, session: SessionDep) -> ProjectOut:
    """One project."""
    try:
        return ProjectOut.model_validate(projects.get_project(session, project_id))
    except projects.ProjectNotFoundError as exc:
        raise _not_found(exc) from None


@router.patch(
    "/{project_id}",
    operation_id="update_project",
    summary="Update a project",
    dependencies=[require(Access.LOCAL)],
    responses={**_NOT_FOUND, **_NAME_TAKEN},
)
def update_project(project_id: str, body: ProjectUpdate, session: SessionDep) -> ProjectOut:
    """Change the fields given in the body; the others are kept."""
    try:
        project = projects.update_project(session, project_id, body.model_dump(exclude_unset=True))
    except projects.ProjectNotFoundError as exc:
        raise _not_found(exc) from None
    except projects.ProjectNameTakenError as exc:
        raise _name_taken(exc) from None
    return ProjectOut.model_validate(project)


@router.delete(
    "/{project_id}",
    operation_id="delete_project",
    summary="Delete a project",
    status_code=204,
    dependencies=[require(Access.LOCAL)],
    responses=_NOT_FOUND,
)
def delete_project(project_id: str, session: SessionDep) -> Response:
    """Delete a project with its sources, scans and graphs. This cannot be undone."""
    try:
        projects.delete_project(session, project_id)
    except projects.ProjectNotFoundError as exc:
        raise _not_found(exc) from None
    return Response(status_code=204)
