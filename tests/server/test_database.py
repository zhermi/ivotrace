from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ivotrace.graph.model import ProvenanceGraph
from ivotrace.scanner import scan
from ivotrace.server.db import migrate
from ivotrace.server.db.base import Base
from ivotrace.server.db.migrate import MIGRATIONS, DatabaseTooNewError
from ivotrace.server.db.models import (
    GraphDataset,
    GraphEdge,
    GraphSnapshot,
    Project,
    Scan,
    Source,
)
from ivotrace.server.db.session import create_db_engine
from ivotrace.server.services.graphs import store_graph
from tests.conftest import CORPUS_SQL
from tests.server.conftest import make_scan


def test_an_empty_database_is_migrated_to_the_models(database_url: str) -> None:
    engine = create_db_engine(database_url)
    try:
        before = migrate.schema_state(engine)
        assert before.current is None
        after = migrate.upgrade(engine)
        assert after.up_to_date
        assert after.current == "0001"
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
        assert migrate.upgrade(engine) == after  # nothing left to do
    finally:
        engine.dispose()


def test_a_database_from_a_newer_version_is_refused(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = '9999_future'"))
    with pytest.raises(DatabaseTooNewError, match="9999_future"):
        migrate.upgrade(engine)


def test_migrations_ship_in_the_package() -> None:
    assert (MIGRATIONS / "env.py").is_file()
    assert (MIGRATIONS / "script.py.mako").is_file()
    assert sorted(p.name for p in (MIGRATIONS / "versions").glob("*.py")) == [
        "0001_initial_schema.py"
    ]


def test_timestamps_are_utc_and_timezone_aware(session: Session) -> None:
    paris = timezone(timedelta(hours=1))
    project = Project(name="p", created_at=datetime(2026, 12, 25, 10, 0, tzinfo=paris))
    session.add(project)
    session.commit()
    session.expire_all()
    stored = session.get(Project, project.id)
    assert stored is not None
    assert stored.created_at == datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
    assert stored.created_at.tzinfo is not None


def test_naive_timestamps_are_rejected(session: Session) -> None:
    session.add(Project(name="p", created_at=datetime(2026, 12, 25, 10, 0)))
    with pytest.raises(Exception, match="timezone-aware"):
        session.commit()


def test_identifiers_are_random_uuids(session: Session) -> None:
    first, second = make_scan(session, "a"), make_scan(session, "b")
    assert first.id != second.id
    assert len(first.id) == 36
    assert first.id.count("-") == 4


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (Source, {"name": "s", "kind": "ftp", "config": {}}),
        (Scan, {"status": "paused"}),
    ],
)
def test_unknown_kinds_and_statuses_are_refused(
    session: Session, model: type[Source] | type[Scan], values: dict[str, object]
) -> None:
    scan = make_scan(session)
    if model is Source:
        row: Source | Scan = Source(project_id=scan.source.project_id, **values)
    else:
        row = Scan(source_id=scan.source_id, **values)
    session.add(row)
    with pytest.raises(IntegrityError):
        session.commit()


def test_project_names_are_unique(session: Session) -> None:
    make_scan(session, "same")
    session.add(Project(name="same"))
    with pytest.raises(IntegrityError):
        session.commit()


def _graph() -> ProvenanceGraph:
    return scan(CORPUS_SQL / "joins")


def test_deleting_a_project_deletes_its_sources_scans_and_graphs(session: Session) -> None:
    kept = make_scan(session, "kept")
    removed = make_scan(session, "removed")
    for item in (kept, removed):
        store_graph(session, item.id, _graph())
    session.commit()

    session.delete(removed.source.project)
    session.commit()

    def count(model: type[object], scan_id: str) -> int:
        column = model.scan_id  # type: ignore[attr-defined]
        return session.scalar(select(func.count()).where(column == scan_id)) or 0

    for model in (GraphSnapshot, GraphDataset, GraphEdge):
        assert count(model, removed.id) == 0
        assert count(model, kept.id) > 0
    assert session.scalar(select(func.count()).select_from(Scan)) == 1
    assert session.scalar(select(func.count()).select_from(Source)) == 1
