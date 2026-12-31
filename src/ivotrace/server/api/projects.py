"""Projects API."""

from __future__ import annotations

from fastapi import APIRouter, Response

from ivotrace.server.api.deps import DispatcherDep, SessionDep, SettingsDep
from ivotrace.server.api.responses import VALIDATION, Cursor, Limit, documented
from ivotrace.server.api.schemas.common import DEFAULT_LIMIT
from ivotrace.server.api.schemas.projects import (
    ProjectCreate,
    ProjectOut,
    ProjectPage,
    ProjectUpdate,
)
from ivotrace.server.security.access import Access, require
from ivotrace.server.services import projects, scans
from ivotrace.server.services.pagination import InvalidCursorError

router = APIRouter(prefix="/projects", tags=["projects"], responses=VALIDATION)

_NOT_FOUND = documented(projects.ProjectNotFoundError)
_NAME_TAKEN = documented(projects.ProjectNameTakenError)


@router.get(
    "",
    operation_id="list_projects",
    summary="List projects",
    dependencies=[require(Access.LOCAL)],
    responses=documented(InvalidCursorError),
)
def list_projects(
    session: SessionDep, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
) -> ProjectPage:
    """Projects, oldest first, one page at a time."""
    items, next_cursor = projects.list_projects(session, limit=limit, cursor=cursor)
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
    project = projects.create_project(session, body.name, body.description, body.default_dialect)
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
    return ProjectOut.model_validate(projects.get_project(session, project_id))


@router.patch(
    "/{project_id}",
    operation_id="update_project",
    summary="Update a project",
    dependencies=[require(Access.LOCAL)],
    responses=documented(projects.ProjectNotFoundError, projects.ProjectNameTakenError),
)
def update_project(project_id: str, body: ProjectUpdate, session: SessionDep) -> ProjectOut:
    """Change the fields given in the body; the others are kept."""
    project = projects.update_project(session, project_id, body.model_dump(exclude_unset=True))
    return ProjectOut.model_validate(project)


@router.delete(
    "/{project_id}",
    operation_id="delete_project",
    summary="Delete a project",
    status_code=204,
    dependencies=[require(Access.LOCAL)],
    responses=_NOT_FOUND,
)
def delete_project(
    project_id: str, session: SessionDep, settings: SettingsDep, dispatcher: DispatcherDep
) -> Response:
    """Delete a project with its sources, scans and graphs; running scans are stopped first.

    This cannot be undone.
    """
    projects.get_project(session, project_id)
    dispatcher.cancel_and_wait(scans.running_scan_ids(session, project_id=project_id))
    projects.delete_project(session, project_id, settings.data_dir)
    return Response(status_code=204)
