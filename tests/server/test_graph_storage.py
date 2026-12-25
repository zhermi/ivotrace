from __future__ import annotations

import gzip
import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from ivotrace.corpus import load_case, run_case
from ivotrace.graph.serialize import dumps
from ivotrace.scanner import scan
from ivotrace.server.db import migrate
from ivotrace.server.db.models import GraphSnapshot
from ivotrace.server.db.session import create_db_engine, session_factory
from ivotrace.server.services.graphs import (
    GraphNotFoundError,
    compress,
    load_graph,
    load_snapshot,
    load_snapshot_text,
    store_graph,
)
from tests.conftest import CORPUS_SQL
from tests.server.conftest import BACKENDS, database, make_scan

CASES = sorted(p.name for p in CORPUS_SQL.iterdir() if (p / "expected.json").is_file())


@pytest.fixture(scope="module", params=BACKENDS)
def shared_session(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Session]:
    """One migrated database for the whole module: storing graphs is what is tested."""
    with database(request.param, tmp_path_factory.mktemp("db")) as url:
        engine = create_db_engine(url)
        migrate.upgrade(engine)
        with session_factory(engine)() as session:
            yield session
        engine.dispose()


@pytest.mark.parametrize("case", CASES)
def test_every_corpus_graph_round_trips_byte_for_byte(shared_session: Session, case: str) -> None:
    graph = run_case(load_case(CORPUS_SQL / case))
    expected = dumps(graph)
    stored = make_scan(shared_session, project_name=f"case {case}")
    store_graph(shared_session, stored.id, graph)
    shared_session.commit()
    shared_session.expire_all()

    assert dumps(load_graph(shared_session, stored.id)) == expected
    assert load_snapshot_text(shared_session, stored.id) == expected
    assert dumps(load_snapshot(shared_session, stored.id)) == expected


def test_the_whole_corpus_as_one_graph_round_trips(shared_session: Session) -> None:
    graph = scan(CORPUS_SQL)
    stored = make_scan(shared_session, project_name="whole corpus")
    store_graph(shared_session, stored.id, graph)
    shared_session.commit()
    shared_session.expire_all()
    assert dumps(load_graph(shared_session, stored.id)) == dumps(graph)


def test_storing_again_replaces_the_graph(shared_session: Session) -> None:
    stored = make_scan(shared_session, project_name="replaced")
    store_graph(shared_session, stored.id, scan(CORPUS_SQL / "joins"))
    shared_session.commit()
    second = scan(CORPUS_SQL / "case_when")
    store_graph(shared_session, stored.id, second)
    shared_session.commit()
    shared_session.expire_all()
    assert dumps(load_graph(shared_session, stored.id)) == dumps(second)


def test_the_snapshot_is_reproducible_and_checked(shared_session: Session) -> None:
    graph = scan(CORPUS_SQL / "joins")
    text = dumps(graph)
    assert compress(text)[4:8] == b"\x00\x00\x00\x00"  # no timestamp in the gzip header
    stored = make_scan(shared_session, project_name="snapshot")
    store_graph(shared_session, stored.id, graph)
    shared_session.commit()
    snapshot = shared_session.get(GraphSnapshot, stored.id)
    assert snapshot is not None
    assert gzip.decompress(snapshot.data).decode("utf-8") == text
    assert snapshot.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert snapshot.size == len(text.encode("utf-8"))
    assert "files" not in snapshot.metadata_json


def test_a_scan_without_graph_is_reported(shared_session: Session, tmp_path: Path) -> None:
    stored = make_scan(shared_session, project_name="empty")
    with pytest.raises(GraphNotFoundError):
        load_graph(shared_session, stored.id)
    with pytest.raises(GraphNotFoundError):
        load_snapshot_text(shared_session, stored.id)
