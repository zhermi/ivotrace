"""Sources API: the code of a project, uploaded or (later) from Git."""

from __future__ import annotations

from fastapi import APIRouter, Response

from ivotrace.server.api.deps import SessionDep
from ivotrace.server.api.responses import VALIDATION, Cursor, Limit, documented
from ivotrace.server.api.schemas.common import DEFAULT_LIMIT
from ivotrace.server.api.schemas.sources import SourceCreate, SourceOut, SourcePage, SourceUpdate
from ivotrace.server.security.access import Access, require
from ivotrace.server.services import sources
from ivotrace.server.services.pagination import InvalidCursorError
from ivotrace.server.services.projects import ProjectNotFoundError

router = APIRouter(tags=["sources"], responses=VALIDATION)


@router.get(
    "/projects/{project_id}/sources",
    operation_id="list_sources",
    summary="List the sources of a project",
    dependencies=[require(Access.LOCAL)],
    responses=documented(ProjectNotFoundError, InvalidCursorError),
)
def list_sources(
    project_id: str, session: SessionDep, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
) -> SourcePage:
    """Sources of a project, oldest first, one page at a time."""
    items, next_cursor = sources.list_sources(session, project_id, limit=limit, cursor=cursor)
    return SourcePage(items=[SourceOut.model_validate(s) for s in items], next_cursor=next_cursor)


@router.post(
    "/projects/{project_id}/sources",
    operation_id="create_source",
    summary="Create a source",
    status_code=201,
    dependencies=[require(Access.LOCAL)],
    responses=documented(
        ProjectNotFoundError, sources.SourceNameTakenError, sources.SourceKindNotSupportedError
    ),
)
def create_source(project_id: str, body: SourceCreate, session: SessionDep) -> SourceOut:
    """Create a source in a project; its name must be unique in the project."""
    source = sources.create_source(
        session, project_id, body.name, body.kind, body.config.model_dump(mode="json")
    )
    return SourceOut.model_validate(source)


@router.get(
    "/sources/{source_id}",
    operation_id="get_source",
    summary="Get a source",
    dependencies=[require(Access.LOCAL)],
    responses=documented(sources.SourceNotFoundError),
)
def get_source(source_id: str, session: SessionDep) -> SourceOut:
    """One source."""
    return SourceOut.model_validate(sources.get_source(session, source_id))


@router.patch(
    "/sources/{source_id}",
    operation_id="update_source",
    summary="Update a source",
    dependencies=[require(Access.LOCAL)],
    responses=documented(sources.SourceNotFoundError, sources.SourceNameTakenError),
)
def update_source(source_id: str, body: SourceUpdate, session: SessionDep) -> SourceOut:
    """Rename a source or replace its configuration; scans already requested keep theirs."""
    changes = body.model_dump(mode="json", exclude_unset=True)
    return SourceOut.model_validate(sources.update_source(session, source_id, changes))


@router.delete(
    "/sources/{source_id}",
    operation_id="delete_source",
    summary="Delete a source",
    status_code=204,
    dependencies=[require(Access.LOCAL)],
    responses=documented(sources.SourceNotFoundError),
)
def delete_source(source_id: str, session: SessionDep) -> Response:
    """Delete a source with its archives, scans and graphs. This cannot be undone."""
    sources.delete_source(session, source_id)
    return Response(status_code=204)
