from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason='needs the server extra: uv sync or pip install ".[server]"')

from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from ivotrace.server.app import create_app
from ivotrace.server.db import migrate
from ivotrace.server.db.models import Project, Scan, Source
from ivotrace.server.db.session import create_db_engine, session_factory
from ivotrace.server.settings import ENV_PREFIX, ServerSettings, load_settings

# Read before the fixtures below clear the IVOTRACE_* variables.
POSTGRES_URL = os.environ.get("IVOTRACE_TEST_DATABASE_URL")
BACKENDS = ["sqlite", "postgresql"]


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The developer's own IVOTRACE_* variables must not change the tests."""
    for name in list(os.environ):
        if name.upper().startswith(ENV_PREFIX):
            monkeypatch.delenv(name)


@contextmanager
def database(backend: str, folder: Path) -> Iterator[str]:
    """URL of an empty database; on PostgreSQL, a throwaway schema of the test server."""
    if backend == "sqlite":
        yield f"sqlite:///{(folder / 'test.db').as_posix()}"
        return
    if not POSTGRES_URL:
        pytest.skip("PostgreSQL tests need IVOTRACE_TEST_DATABASE_URL")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(POSTGRES_URL)
    try:
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        url = make_url(POSTGRES_URL).update_query_dict({"options": f"-csearch_path={schema}"})
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture(params=BACKENDS)
def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    with database(request.param, tmp_path) as url:
        yield url


@pytest.fixture
def engine(database_url: str) -> Iterator[Engine]:
    """A migrated database."""
    engine = create_db_engine(database_url)
    migrate.upgrade(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with session_factory(engine)() as session:
        yield session


def make_scan(session: Session, project_name: str = "warehouse") -> Scan:
    """A project with one upload source and one scan, committed."""
    project = Project(name=project_name)
    source = Source(project=project, name="sql", kind="upload", config={})
    scan = Scan(source=source)
    session.add_all([project, source, scan])
    session.commit()
    return scan


@pytest.fixture
def settings(tmp_path: Path, database_url: str) -> ServerSettings:
    return load_settings(data_dir=tmp_path / "instance", database_url=database_url)


@pytest.fixture
def client(settings: ServerSettings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client
