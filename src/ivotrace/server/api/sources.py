"""Sources API: the code of a project, uploaded or (later) from Git."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool

from ivotrace.server.api.deps import DispatcherDep, SessionDep, SettingsDep
from ivotrace.server.api.responses import VALIDATION, Cursor, Limit, documented
from ivotrace.server.api.schemas.common import DEFAULT_LIMIT
from ivotrace.server.api.schemas.sources import (
    ArchiveOut,
    ArchivePage,
    SourceCreate,
    SourceOut,
    SourcePage,
    SourceUpdate,
)
from ivotrace.server.errors import ApiError, ErrorResponse
from ivotrace.server.security.access import Access, require
from ivotrace.server.services import scans, sources, uploads
from ivotrace.server.services.archives import (
    ArchiveInvalidError,
    ArchiveLimits,
    ArchiveTooLargeError,
    Receiver,
    new_upload_file,
)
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
def delete_source(
    source_id: str, session: SessionDep, settings: SettingsDep, dispatcher: DispatcherDep
) -> Response:
    """Delete a source with its archives, scans and graphs; its running scans are stopped first.

    This cannot be undone.
    """
    sources.get_source(session, source_id)
    dispatcher.cancel_and_wait(scans.running_scan_ids(session, source_id=source_id))
    sources.delete_source(session, source_id, settings.data_dir)
    return Response(status_code=204)


ZIP_TYPES = frozenset(
    {"application/zip", "application/x-zip-compressed", "application/octet-stream"}
)
"""Accepted request types: browsers on Windows send ``application/x-zip-compressed``."""

_UPLOAD_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": "The ZIP archive itself, as the raw request body.",
        "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.post(
    "/sources/{source_id}/upload",
    operation_id="upload_archive",
    summary="Upload an archive",
    status_code=201,
    dependencies=[require(Access.LOCAL)],
    openapi_extra=_UPLOAD_BODY,
    responses={
        200: {"model": ArchiveOut, "description": "This archive was already kept."},
        **documented(sources.SourceNotFoundError, ArchiveInvalidError, ArchiveTooLargeError),
        415: {"model": ErrorResponse, "description": "UNSUPPORTED_MEDIA_TYPE"},
    },
)
async def upload_archive(
    source_id: str, request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> ArchiveOut:
    """Send a ZIP archive of code (the raw body, `Content-Type: application/zip`).

    The archive is checked before it is kept: relative and portable names, no
    links or special files, no encryption, and limits on its size, number of
    files and compression ratio. Sending the same archive again keeps one copy
    and makes it the latest archive of the source again.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ZIP_TYPES:
        raise ApiError(
            415,
            "UNSUPPORTED_MEDIA_TYPE",
            "send the archive as the raw request body with Content-Type: application/zip",
        )
    limits = ArchiveLimits.from_settings(settings)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limits.max_upload_size:
        raise ArchiveTooLargeError("max_upload_size", limits.max_upload_size)
    await run_in_threadpool(sources.get_source, session, source_id)

    receiver = await run_in_threadpool(
        Receiver, new_upload_file(settings.data_dir), limits.max_upload_size
    )
    try:
        async for chunk in request.stream():
            await run_in_threadpool(receiver.write, chunk)
        sha256 = receiver.close()
        archive, created = await run_in_threadpool(
            uploads.store_upload,
            session,
            settings.data_dir,
            source_id,
            receiver.path,
            sha256,
            receiver.size,
            limits,
        )
    finally:
        receiver.discard()
    if not created:
        response.status_code = 200
    return ArchiveOut.model_validate(archive)


@router.get(
    "/sources/{source_id}/archives",
    operation_id="list_archives",
    summary="List the archives of a source",
    dependencies=[require(Access.LOCAL)],
    responses=documented(sources.SourceNotFoundError, InvalidCursorError),
)
def list_archives(
    source_id: str, session: SessionDep, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
) -> ArchivePage:
    """Archives of a source, by first upload, one page at a time."""
    items, next_cursor = uploads.list_archives(session, source_id, limit=limit, cursor=cursor)
    return ArchivePage(items=[ArchiveOut.model_validate(a) for a in items], next_cursor=next_cursor)
