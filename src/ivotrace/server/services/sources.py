"""Sources of a project: create, read, list, update and delete."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ivotrace.server.db.models import Source, SourceKind
from ivotrace.server.services.archives import remove_source_archives
from ivotrace.server.services.errors import ConflictError, InvalidRequestError, NotFoundError
from ivotrace.server.services.pagination import paginate
from ivotrace.server.services.projects import get_project

SUPPORTED_KINDS = frozenset({SourceKind.UPLOAD})
UPDATABLE = frozenset({"name", "config"})


class SourceNotFoundError(NotFoundError):
    """No source has this id."""

    code = "SOURCE_NOT_FOUND"

    def __init__(self, source_id: str) -> None:
        super().__init__(f"source {source_id} does not exist", source_id=source_id)


class SourceNameTakenError(ConflictError):
    """Another source of the same project already has this name."""

    code = "SOURCE_NAME_TAKEN"

    def __init__(self, project_id: str, name: str) -> None:
        super().__init__(
            f"the project already has a source named {name!r}", project_id=project_id, name=name
        )


class SourceKindNotSupportedError(InvalidRequestError):
    """This kind of source cannot be created yet."""

    code = "SOURCE_KIND_NOT_SUPPORTED"

    def __init__(self, kind: str) -> None:
        supported = ", ".join(sorted(SUPPORTED_KINDS))
        super().__init__(
            f"sources of kind {kind!r} are not supported yet; supported: {supported}", kind=kind
        )


def _name_taken(session: Session, project_id: str, name: str, except_id: str | None) -> bool:
    query = select(Source.id).where(Source.project_id == project_id, Source.name == name)
    if except_id is not None:
        query = query.where(Source.id != except_id)
    return session.scalar(query) is not None


def _commit(session: Session, project_id: str, name: str) -> None:
    try:
        session.commit()
    except IntegrityError:
        # Another request took the name between the check and the commit.
        session.rollback()
        raise SourceNameTakenError(project_id, name) from None


def create_source(
    session: Session,
    project_id: str,
    name: str,
    kind: SourceKind = SourceKind.UPLOAD,
    config: dict[str, Any] | None = None,
) -> Source:
    """Create a source in a project; ``config`` must already be validated for ``kind``."""
    get_project(session, project_id)
    if kind not in SUPPORTED_KINDS:
        raise SourceKindNotSupportedError(kind.value)
    if _name_taken(session, project_id, name, except_id=None):
        raise SourceNameTakenError(project_id, name)
    source = Source(project_id=project_id, name=name, kind=kind.value, config=config or {})
    session.add(source)
    _commit(session, project_id, name)
    return source


def get_source(session: Session, source_id: str) -> Source:
    """The source ``source_id``; raise :class:`SourceNotFoundError` if there is none."""
    source = session.get(Source, source_id)
    if source is None:
        raise SourceNotFoundError(source_id)
    return source


def list_sources(
    session: Session, project_id: str, *, limit: int, cursor: str | None = None
) -> tuple[Sequence[Source], str | None]:
    """One page of a project's sources, oldest first, and the cursor of the next page."""
    get_project(session, project_id)
    return paginate(
        session,
        select(Source).where(Source.project_id == project_id),
        Source.created_at,
        Source.id,
        limit=limit,
        cursor=cursor,
    )


def update_source(session: Session, source_id: str, changes: dict[str, Any]) -> Source:
    """Apply ``changes`` (a subset of name and config) to a source."""
    unknown = set(changes) - UPDATABLE
    if unknown:
        raise ValueError(f"cannot update {', '.join(sorted(unknown))}")
    source = get_source(session, source_id)
    name = changes.get("name", source.name)
    if "name" in changes and _name_taken(session, source.project_id, name, except_id=source_id):
        raise SourceNameTakenError(source.project_id, name)
    for key, value in changes.items():
        setattr(source, key, value)
    _commit(session, source.project_id, name)
    return source


def delete_source(session: Session, source_id: str, data_dir: Path) -> None:
    """Delete a source with its archives, scans and graphs."""
    session.delete(get_source(session, source_id))
    session.commit()
    remove_source_archives(data_dir, source_id)
