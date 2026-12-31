"""Scans API: queue a scan, follow it, read its log, cancel it."""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import PlainTextResponse

from ivotrace.server.api.deps import DispatcherDep, SessionDep
from ivotrace.server.api.responses import (
    VALIDATION,
    Cursor,
    Limit,
    documented,
    documented_as_json,
)
from ivotrace.server.api.schemas.common import DEFAULT_LIMIT
from ivotrace.server.api.schemas.scans import ScanCreate, ScanOut, ScanPage
from ivotrace.server.db.models import ScanStatus
from ivotrace.server.security.access import Access, require
from ivotrace.server.services import scans
from ivotrace.server.services.pagination import InvalidCursorError
from ivotrace.server.services.projects import ProjectNotFoundError
from ivotrace.server.services.sources import SourceNotFoundError
from ivotrace.server.services.uploads import ArchiveNotFoundError

router = APIRouter(tags=["scans"], responses=VALIDATION)


@router.post(
    "/sources/{source_id}/scans",
    operation_id="create_scan",
    summary="Scan a source",
    status_code=202,
    dependencies=[require(Access.LOCAL)],
    responses=documented(SourceNotFoundError, ArchiveNotFoundError, scans.SourceHasNoArchiveError),
)
def create_scan(
    source_id: str, session: SessionDep, dispatcher: DispatcherDep, body: ScanCreate | None = None
) -> ScanOut:
    """Queue a scan of the source's latest archive (or of `archive`); it runs in the background.

    Follow it with `GET /scans/{scan_id}` until its status is `succeeded`,
    `failed` or `cancelled`.
    """
    scan = scans.request_scan(session, source_id, body.archive if body else None)
    dispatcher.wake()
    return ScanOut.model_validate(scan)


@router.get(
    "/projects/{project_id}/scans",
    operation_id="list_scans",
    summary="List the scans of a project",
    dependencies=[require(Access.LOCAL)],
    responses=documented(ProjectNotFoundError, InvalidCursorError),
)
def list_scans(
    project_id: str, session: SessionDep, limit: Limit = DEFAULT_LIMIT, cursor: Cursor = None
) -> ScanPage:
    """Scans of all the sources of a project, oldest first, one page at a time."""
    items, next_cursor = scans.list_project_scans(session, project_id, limit=limit, cursor=cursor)
    return ScanPage(items=[ScanOut.model_validate(s) for s in items], next_cursor=next_cursor)


@router.get(
    "/scans/{scan_id}",
    operation_id="get_scan",
    summary="Get a scan",
    dependencies=[require(Access.LOCAL)],
    responses=documented(scans.ScanNotFoundError),
)
def get_scan(scan_id: str, session: SessionDep) -> ScanOut:
    """One scan, with its status."""
    return ScanOut.model_validate(scans.get_scan(session, scan_id))


@router.get(
    "/scans/{scan_id}/log",
    operation_id="get_scan_log",
    summary="Get the log of a scan",
    response_class=PlainTextResponse,
    dependencies=[require(Access.LOCAL)],
    responses={
        200: {"content": {"text/plain": {"schema": {"type": "string"}}}},
        **documented_as_json(scans.ScanNotFoundError),
    },
)
def get_scan_log(scan_id: str, session: SessionDep) -> PlainTextResponse:
    """The log of a finished scan, as plain text (empty while it runs)."""
    scan = scans.get_scan(session, scan_id)
    return PlainTextResponse(scan.log, headers={"X-Log-Truncated": str(scan.log_truncated).lower()})


@router.post(
    "/scans/{scan_id}/cancel",
    operation_id="cancel_scan",
    summary="Cancel a scan",
    dependencies=[require(Access.LOCAL)],
    responses={
        202: {"model": ScanOut, "description": "The running scan is being stopped."},
        **documented(scans.ScanNotFoundError, scans.ScanFinishedError),
    },
)
def cancel_scan(
    scan_id: str, session: SessionDep, dispatcher: DispatcherDep, response: Response
) -> ScanOut:
    """Cancel a queued scan at once (200), or stop a running one (202, then `cancelled`)."""
    scan = scans.cancel_queued(session, scan_id)
    if scan.status == ScanStatus.RUNNING.value:
        dispatcher.cancel(scan_id)
        response.status_code = 202
    return ScanOut.model_validate(scan)
