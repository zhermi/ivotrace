"""Scans of a source: request, read, list, cancel, and record how they end.

A scan is a job (ADR 0009): requesting one only queues it, with its options
and archive frozen; the dispatcher (``workers.dispatcher``) runs it later.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ivotrace.server.db.base import utc_now
from ivotrace.server.db.models import Scan, ScanStatus, Source
from ivotrace.server.services.errors import ConflictError, NotFoundError
from ivotrace.server.services.pagination import paginate
from ivotrace.server.services.projects import get_project
from ivotrace.server.services.sources import get_source
from ivotrace.server.services.uploads import get_archive, latest_archive
from ivotrace.server.workers.job import SCAN_CANCELLED, SCAN_INTERRUPTED

FINAL = frozenset({ScanStatus.SUCCEEDED, ScanStatus.FAILED, ScanStatus.CANCELLED})


class ScanNotFoundError(NotFoundError):
    """No scan has this id."""

    code = "SCAN_NOT_FOUND"

    def __init__(self, scan_id: str) -> None:
        super().__init__(f"scan {scan_id} does not exist", scan_id=scan_id)


class ScanFinishedError(ConflictError):
    """The scan is over: it cannot be cancelled any more."""

    code = "SCAN_FINISHED"

    def __init__(self, scan_id: str, status: str) -> None:
        super().__init__(f"scan {scan_id} is already {status}", scan_id=scan_id, status=status)


class SourceHasNoArchiveError(ConflictError):
    """The source has nothing to scan yet."""

    code = "SOURCE_HAS_NO_ARCHIVE"

    def __init__(self, source_id: str) -> None:
        super().__init__(
            f"source {source_id} has no archive yet; upload one first", source_id=source_id
        )


def frozen_options(source: Source) -> dict[str, Any]:
    """The options a scan of ``source`` uses now: its configuration, then the project's dialect."""
    options = dict(source.config)
    if not options.get("dialect"):
        options["dialect"] = source.project.default_dialect
    return options


def request_scan(session: Session, source_id: str, archive_sha256: str | None = None) -> Scan:
    """Queue a scan of a source's latest archive, or of the archive ``archive_sha256``."""
    source = get_source(session, source_id)
    if archive_sha256 is not None:
        archive = get_archive(session, source_id, archive_sha256)
    else:
        found = latest_archive(session, source_id)
        if found is None:
            raise SourceHasNoArchiveError(source_id)
        archive = found
    scan = Scan(
        source_id=source.id,
        status=ScanStatus.QUEUED.value,
        revision=archive.sha256,
        options=frozen_options(source),
    )
    session.add(scan)
    session.commit()
    return scan


def get_scan(session: Session, scan_id: str) -> Scan:
    """The scan ``scan_id``; raise :class:`ScanNotFoundError` if there is none."""
    scan = session.get(Scan, scan_id)
    if scan is None:
        raise ScanNotFoundError(scan_id)
    return scan


def list_project_scans(
    session: Session, project_id: str, *, limit: int, cursor: str | None = None
) -> tuple[Sequence[Scan], str | None]:
    """One page of the scans of a project's sources, oldest first."""
    get_project(session, project_id)
    return paginate(
        session,
        select(Scan).join(Source).where(Source.project_id == project_id),
        Scan.created_at,
        Scan.id,
        limit=limit,
        cursor=cursor,
    )


def cancel_queued(session: Session, scan_id: str) -> Scan:
    """Cancel a scan that has not started; a running one is left to the dispatcher.

    Returns the scan as it is after the attempt: ``cancelled``, or still
    ``running`` (the caller then asks the dispatcher to stop it). Raises
    :class:`ScanFinishedError` for a scan that is over.
    """
    scan = get_scan(session, scan_id)
    if ScanStatus(scan.status) in FINAL:
        raise ScanFinishedError(scan_id, scan.status)
    now = utc_now()
    result = session.execute(
        update(Scan)
        .where(Scan.id == scan_id, Scan.status == ScanStatus.QUEUED.value)
        .values(
            status=ScanStatus.CANCELLED.value,
            finished_at=now,
            error_code=SCAN_CANCELLED,
            error="the scan was cancelled before it started",
        )
    )
    session.commit()
    session.refresh(scan)
    if getattr(result, "rowcount", 0) == 0 and ScanStatus(scan.status) in FINAL:
        # It ended between the read and the update.
        raise ScanFinishedError(scan_id, scan.status)
    return scan


def claim_next(session: Session) -> Scan | None:
    """Mark the oldest queued scan as running and return it; ``None`` when none is queued."""
    while True:
        candidate = session.scalar(
            select(Scan)
            .where(Scan.status == ScanStatus.QUEUED.value)
            .order_by(Scan.created_at, Scan.id)
            .limit(1)
        )
        if candidate is None:
            return None
        result = session.execute(
            update(Scan)
            .where(Scan.id == candidate.id, Scan.status == ScanStatus.QUEUED.value)
            .values(status=ScanStatus.RUNNING.value, started_at=utc_now())
        )
        session.commit()
        if getattr(result, "rowcount", 0) == 1:
            session.refresh(candidate)
            return candidate
        # Cancelled meanwhile: try the next one.


def finish(
    session: Session,
    scan_id: str,
    status: ScanStatus,
    *,
    log: str,
    log_truncated: bool,
    error_code: str | None = None,
    error: str | None = None,
    stats: dict[str, Any] | None = None,
    finished_at: datetime | None = None,
) -> None:
    """Record the end of a running scan (the caller commits). A deleted scan is ignored."""
    session.execute(
        update(Scan)
        .where(Scan.id == scan_id, Scan.status == ScanStatus.RUNNING.value)
        .values(
            status=status.value,
            finished_at=finished_at or utc_now(),
            log=log,
            log_truncated=log_truncated,
            error_code=error_code,
            error=error,
            stats=stats,
        )
    )


def mark_interrupted(session: Session) -> int:
    """At startup: running scans were interrupted by a stop of the server; mark them failed."""
    result = session.execute(
        update(Scan)
        .where(Scan.status == ScanStatus.RUNNING.value)
        .values(
            status=ScanStatus.FAILED.value,
            finished_at=utc_now(),
            error_code=SCAN_INTERRUPTED,
            error="the server stopped while the scan was running; start it again",
        )
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def running_scan_ids(
    session: Session, *, project_id: str | None = None, source_id: str | None = None
) -> list[str]:
    """Ids of the queued or running scans of a project or a source."""
    query = (
        select(Scan.id)
        .join(Source)
        .where(Scan.status.in_([ScanStatus.QUEUED.value, ScanStatus.RUNNING.value]))
    )
    if project_id is not None:
        query = query.where(Source.project_id == project_id)
    if source_id is not None:
        query = query.where(Scan.source_id == source_id)
    return list(session.scalars(query))
