"""Projects: create, read, list, update and delete."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ivotrace.server.db.models import Project, Source
from ivotrace.server.services.archives import remove_source_archives
from ivotrace.server.services.errors import ConflictError, NotFoundError
from ivotrace.server.services.pagination import paginate

UPDATABLE = frozenset({"name", "description", "default_dialect"})


class ProjectNotFoundError(NotFoundError):
    """No project has this id."""

    code = "PROJECT_NOT_FOUND"

    def __init__(self, project_id: str) -> None:
        super().__init__(f"project {project_id} does not exist", project_id=project_id)
        self.project_id = project_id


class ProjectNameTakenError(ConflictError):
    """Another project already has this name."""

    code = "PROJECT_NAME_TAKEN"

    def __init__(self, name: str) -> None:
        super().__init__(f"a project named {name!r} already exists", name=name)
        self.name = name


def _name_taken(session: Session, name: str, except_id: str | None = None) -> bool:
    query = select(Project.id).where(Project.name == name)
    if except_id is not None:
        query = query.where(Project.id != except_id)
    return session.scalar(query) is not None


def _commit(session: Session, name: str) -> None:
    try:
        session.commit()
    except IntegrityError:
        # Another request took the name between the check and the commit.
        session.rollback()
        raise ProjectNameTakenError(name) from None


def create_project(
    session: Session, name: str, description: str = "", default_dialect: str | None = None
) -> Project:
    """Create a project; raise :class:`ProjectNameTakenError` if the name is used."""
    if _name_taken(session, name):
        raise ProjectNameTakenError(name)
    project = Project(name=name, description=description, default_dialect=default_dialect)
    session.add(project)
    _commit(session, name)
    return project


def get_project(session: Session, project_id: str) -> Project:
    """The project ``project_id``; raise :class:`ProjectNotFoundError` if there is none."""
    project = session.get(Project, project_id)
    if project is None:
        raise ProjectNotFoundError(project_id)
    return project


def list_projects(
    session: Session, *, limit: int, cursor: str | None = None
) -> tuple[Sequence[Project], str | None]:
    """One page of projects, oldest first, and the cursor of the next page."""
    return paginate(
        session, select(Project), Project.created_at, Project.id, limit=limit, cursor=cursor
    )


def update_project(session: Session, project_id: str, changes: dict[str, Any]) -> Project:
    """Apply ``changes`` (a subset of name, description, default_dialect) to a project."""
    unknown = set(changes) - UPDATABLE
    if unknown:
        raise ValueError(f"cannot update {', '.join(sorted(unknown))}")
    project = get_project(session, project_id)
    name = changes.get("name", project.name)
    if "name" in changes and _name_taken(session, name, except_id=project_id):
        raise ProjectNameTakenError(name)
    for key, value in changes.items():
        setattr(project, key, value)
    _commit(session, name)
    return project


def delete_project(session: Session, project_id: str, data_dir: Path) -> None:
    """Delete a project with its sources, their archives, scans and graphs."""
    project = get_project(session, project_id)
    source_ids = list(session.scalars(select(Source.id).where(Source.project_id == project_id)))
    session.delete(project)
    session.commit()
    for source_id in source_ids:
        remove_source_archives(data_dir, source_id)
