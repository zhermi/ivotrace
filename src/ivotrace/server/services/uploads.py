"""Archives of a source: keep a received archive, list them, pick one to scan.

Every archive is kept (ADR 0009), once per source and SHA-256. Uploading the
same bytes again only updates ``uploaded_at``, which makes that archive the
source's latest one again.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ivotrace.server.db.base import utc_now
from ivotrace.server.db.models import SourceArchive
from ivotrace.server.services.archives import ArchiveLimits, archive_path, check_archive
from ivotrace.server.services.errors import NotFoundError
from ivotrace.server.services.pagination import paginate
from ivotrace.server.services.sources import get_source


class ArchiveNotFoundError(NotFoundError):
    """The source has no archive with this SHA-256."""

    code = "ARCHIVE_NOT_FOUND"

    def __init__(self, source_id: str, sha256: str) -> None:
        super().__init__(
            f"source {source_id} has no archive {sha256}", source_id=source_id, sha256=sha256
        )


def _find(session: Session, source_id: str, sha256: str) -> SourceArchive | None:
    query = select(SourceArchive).where(
        SourceArchive.source_id == source_id, SourceArchive.sha256 == sha256
    )
    return session.scalar(query)


def store_upload(
    session: Session,
    data_dir: Path,
    source_id: str,
    received: Path,
    sha256: str,
    size: int,
    limits: ArchiveLimits,
) -> tuple[SourceArchive, bool]:
    """Check the archive received at ``received`` and keep it; return it and whether it is new.

    ``received`` is moved into the instance's archives when it is new, and
    left for the caller to delete otherwise. Raise the errors of
    :func:`~ivotrace.server.services.archives.check_archive` when it is refused.
    """
    get_source(session, source_id)
    existing = _find(session, source_id, sha256)
    if existing is None:
        contents = check_archive(received, limits)
        target = archive_path(data_dir, source_id, sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        received.replace(target)
        now = utc_now()
        archive = SourceArchive(
            source_id=source_id,
            sha256=sha256,
            size=size,
            extracted_size=contents.extracted_size,
            file_count=contents.file_count,
            created_at=now,
            uploaded_at=now,
        )
        session.add(archive)
        try:
            session.commit()
            return archive, True
        except IntegrityError:
            # The same bytes were uploaded at the same time; the file is identical.
            session.rollback()
            existing = _find(session, source_id, sha256)
            if existing is None:
                raise
    existing.uploaded_at = utc_now()
    session.commit()
    return existing, False


def list_archives(
    session: Session, source_id: str, *, limit: int, cursor: str | None = None
) -> tuple[Sequence[SourceArchive], str | None]:
    """One page of a source's archives, by first upload, and the cursor of the next page."""
    get_source(session, source_id)
    return paginate(
        session,
        select(SourceArchive).where(SourceArchive.source_id == source_id),
        SourceArchive.created_at,
        SourceArchive.id,
        limit=limit,
        cursor=cursor,
    )


def get_archive(session: Session, source_id: str, sha256: str) -> SourceArchive:
    """The archive ``sha256`` of a source; raise :class:`ArchiveNotFoundError` otherwise."""
    get_source(session, source_id)
    archive = _find(session, source_id, sha256)
    if archive is None:
        raise ArchiveNotFoundError(source_id, sha256)
    return archive


def latest_archive(session: Session, source_id: str) -> SourceArchive | None:
    """The archive uploaded last to a source, if any."""
    query = (
        select(SourceArchive)
        .where(SourceArchive.source_id == source_id)
        .order_by(SourceArchive.uploaded_at.desc(), SourceArchive.id.desc())
        .limit(1)
    )
    return session.scalar(query)
