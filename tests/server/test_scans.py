"""Scan jobs through the API: queue, dispatch, cancel, restart (ADR 0009)."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ivotrace import cli
from ivotrace.server.app import create_app
from ivotrace.server.db.models import Project, Scan, ScanStatus, Source
from ivotrace.server.db.session import create_db_engine, session_factory
from ivotrace.server.services.archives import archive_dir
from ivotrace.server.services.graphs import load_snapshot_text
from ivotrace.server.settings import ServerSettings, load_settings
from tests.conftest import CORPUS_SQL
from tests.server.test_archives import SQL, build
from tests.server.test_workers import _zip_folder

ZIP = {"Content-Type": "application/zip"}
FINAL = {"succeeded", "failed", "cancelled"}
LOOPING = "tests.server.fake_parsers:looping"


def _source(client: TestClient, *, dialect: str | None = None, name: str = "warehouse") -> str:
    project = client.post("/api/v1/projects", json={"name": name, "default_dialect": dialect})
    assert project.status_code == 201, project.text
    source = client.post(f"/api/v1/projects/{project.json()['id']}/sources", json={"name": "sql"})
    assert source.status_code == 201, source.text
    source_id: str = source.json()["id"]
    return source_id


def _upload(client: TestClient, source_id: str, data: bytes) -> str:
    response = client.post(f"/api/v1/sources/{source_id}/upload", content=data, headers=ZIP)
    assert response.status_code in {200, 201}, response.text
    sha: str = response.json()["sha256"]
    return sha


def _scan(client: TestClient, source_id: str, **body: Any) -> dict[str, Any]:
    response = client.post(f"/api/v1/sources/{source_id}/scans", json=body or None)
    assert response.status_code == 202, response.text
    scan: dict[str, Any] = response.json()
    return scan


def _wait(
    client: TestClient, scan_id: str, statuses: set[str] = FINAL, timeout: float = 90
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        scan: dict[str, Any] = client.get(f"/api/v1/scans/{scan_id}").json()
        if scan["status"] in statuses:
            return scan
        time.sleep(0.2)
    pytest.fail(f"scan {scan_id} did not reach {statuses} in {timeout} seconds")


@pytest.fixture
def looping_app(tmp_path: Path, database_url: str) -> Iterator[tuple[TestClient, ServerSettings]]:
    """A server whose scans loop until they are stopped, two at a time."""
    settings = load_settings(
        data_dir=tmp_path / "looping", database_url=database_url, scan_workers=2, scan_timeout=120
    )
    app = create_app(settings, scan_parsers=LOOPING)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, settings


def test_a_scan_runs_and_stores_the_graph_of_ivotrace_scan(
    client: TestClient, settings: ServerSettings, tmp_path: Path
) -> None:
    folder = tmp_path / "case"
    shutil.copytree(CORPUS_SQL / "multi_file_view_chain", folder)
    archive = _zip_folder(folder, tmp_path / "case.zip")
    expected = tmp_path / "cli.json"
    assert (
        cli.main(["scan", str(folder), "--dialect", "postgres", "--output", str(expected), "-q"])
        == 0
    )

    source_id = _source(client, dialect="postgres")
    sha = _upload(client, source_id, archive.read_bytes())
    queued = _scan(client, source_id)
    assert queued["status"] == "queued"
    assert queued["revision"] == sha
    assert queued["options"]["dialect"] == "postgres"  # the project's dialect, frozen

    scan = _wait(client, queued["id"])
    assert scan["status"] == "succeeded", scan
    assert scan["started_at"] is not None
    assert scan["finished_at"] >= scan["started_at"]
    files = len(json.loads(expected.read_text(encoding="utf-8"))["metadata"]["files"])
    assert scan["stats"]["files"] == files
    assert scan["stats"]["edges"] > 0
    assert (scan["error_code"], scan["error"], scan["log_truncated"]) == (None, None, False)

    log = client.get(f"/api/v1/scans/{scan['id']}/log")
    assert log.headers["content-type"].startswith("text/plain")
    assert log.headers["x-log-truncated"] == "false"
    assert f"scanned {files} file(s)" in log.text

    engine = create_db_engine(settings.resolved_database_url)
    try:
        with session_factory(engine)() as session:
            assert load_snapshot_text(session, scan["id"]) == expected.read_text(encoding="utf-8")
    finally:
        engine.dispose()
    assert not (settings.data_dir / "tmp" / "scans" / scan["id"]).exists()


def test_options_are_frozen_when_the_scan_is_queued(
    looping_app: tuple[TestClient, ServerSettings],
) -> None:
    client, _ = looping_app
    source_id = _source(client)
    _upload(client, source_id, build(("a.sql", SQL)))
    scan = _scan(client, source_id)
    patched = client.patch(f"/api/v1/sources/{source_id}", json={"config": {"dialect": "tsql"}})
    assert patched.status_code == 200
    assert client.get(f"/api/v1/scans/{scan['id']}").json()["options"]["dialect"] is None
    client.post(f"/api/v1/scans/{scan['id']}/cancel")


def test_an_older_archive_can_be_scanned_again(client: TestClient) -> None:
    source_id = _source(client)
    old = _upload(client, source_id, build(("a.sql", SQL)))
    new = _upload(client, source_id, build(("a.sql", SQL), ("b.sql", SQL)))
    latest = _wait(client, _scan(client, source_id)["id"])
    again = _wait(client, _scan(client, source_id, archive=old)["id"])
    assert (latest["revision"], latest["stats"]["files"]) == (new, 2)
    assert (again["revision"], again["stats"]["files"]) == (old, 1)


def test_scan_requests_that_cannot_be_served(client: TestClient) -> None:
    source_id = _source(client)
    response = client.post(f"/api/v1/sources/{source_id}/scans")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SOURCE_HAS_NO_ARCHIVE"

    _upload(client, source_id, build(("a.sql", SQL)))
    unknown = hashlib.sha256(b"never uploaded").hexdigest()
    response = client.post(f"/api/v1/sources/{source_id}/scans", json={"archive": unknown})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ARCHIVE_NOT_FOUND"

    response = client.post(f"/api/v1/sources/{source_id}/scans", json={"archive": "not-a-sha"})
    assert response.status_code == 422
    response = client.post("/api/v1/sources/no-such-id/scans")
    assert response.json()["error"]["code"] == "SOURCE_NOT_FOUND"
    for url in ("/api/v1/scans/no-such-id", "/api/v1/scans/no-such-id/log"):
        response = client.get(url)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "SCAN_NOT_FOUND"
    assert client.post("/api/v1/scans/no-such-id/cancel").status_code == 404


def test_a_failed_scan_says_why(client: TestClient) -> None:
    source_id = _source(client)
    _upload(client, source_id, build(("readme.md", b"# no SQL here\n")))
    scan = _wait(client, _scan(client, source_id)["id"])
    assert (scan["status"], scan["error_code"]) == ("failed", "SCAN_NO_FILES")
    assert scan["stats"] is None
    assert scan["error"] in client.get(f"/api/v1/scans/{scan['id']}/log").text
    graph = client.get(f"/api/v1/scans/{scan['id']}")
    assert graph.status_code == 200


def test_at_most_scan_workers_run_at_once_and_scans_can_be_cancelled(
    looping_app: tuple[TestClient, ServerSettings],
) -> None:
    client, _ = looping_app
    source_id = _source(client)
    _upload(client, source_id, build(("a.sql", SQL)))
    ids = [_scan(client, source_id)["id"] for _ in range(3)]

    deadline = time.monotonic() + 30
    statuses: list[str] = []
    while time.monotonic() < deadline:
        statuses = [client.get(f"/api/v1/scans/{i}").json()["status"] for i in ids]
        assert statuses.count("running") <= 2
        if statuses.count("running") == 2:
            break
        time.sleep(0.2)
    assert sorted(statuses) == ["queued", "running", "running"]
    assert client.get("/api/v1/health").status_code == 200  # the server answers meanwhile

    queued = ids[statuses.index("queued")]
    response = client.post(f"/api/v1/scans/{queued}/cancel")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error_code"]) == (
        "cancelled",
        "SCAN_CANCELLED",
    )

    running = ids[statuses.index("running")]
    asked = time.monotonic()
    response = client.post(f"/api/v1/scans/{running}/cancel")
    assert response.status_code == 202
    assert response.json()["status"] == "running"
    stopped = _wait(client, running, timeout=10)
    assert time.monotonic() - asked < 5
    assert (stopped["status"], stopped["error_code"]) == ("cancelled", "SCAN_CANCELLED")

    response = client.post(f"/api/v1/scans/{running}/cancel")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SCAN_FINISHED"
    last = ids[statuses.index("running", statuses.index("running") + 1)]
    client.post(f"/api/v1/scans/{last}/cancel")
    _wait(client, last, timeout=10)


def test_deleting_a_source_stops_its_running_scan(
    looping_app: tuple[TestClient, ServerSettings],
) -> None:
    client, settings = looping_app
    source_id = _source(client)
    _upload(client, source_id, build(("a.sql", SQL)))
    scan = _wait(client, _scan(client, source_id)["id"], {"running"})
    started = time.monotonic()
    assert client.delete(f"/api/v1/sources/{source_id}").status_code == 204
    assert time.monotonic() - started < 10
    assert client.get(f"/api/v1/scans/{scan['id']}").status_code == 404
    assert not archive_dir(settings.data_dir, source_id).exists()
    assert not (settings.data_dir / "tmp" / "scans" / scan["id"]).exists()


def test_deleting_a_project_stops_its_running_scans(
    looping_app: tuple[TestClient, ServerSettings],
) -> None:
    client, settings = looping_app
    source_id = _source(client)
    _upload(client, source_id, build(("a.sql", SQL)))
    scan = _wait(client, _scan(client, source_id)["id"], {"running"})
    project_id = client.get(f"/api/v1/sources/{source_id}").json()["project_id"]
    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 204
    assert client.get(f"/api/v1/scans/{scan['id']}").status_code == 404
    assert not archive_dir(settings.data_dir, source_id).exists()


def test_a_scan_left_running_by_a_crash_is_failed_at_startup(settings: ServerSettings) -> None:
    with TestClient(create_app(settings)):
        pass  # creates the database
    engine = create_db_engine(settings.resolved_database_url)
    try:
        with session_factory(engine)() as session:
            source = Source(project=Project(name="p"), name="s", kind="upload", config={})
            scan = Scan(source=source, status=ScanStatus.RUNNING.value, revision="a" * 64)
            session.add(scan)
            session.commit()
            scan_id = scan.id
    finally:
        engine.dispose()

    with TestClient(create_app(settings)) as client:
        scan_out = client.get(f"/api/v1/scans/{scan_id}").json()
    assert (scan_out["status"], scan_out["error_code"]) == ("failed", "SCAN_INTERRUPTED")
    assert scan_out["finished_at"] is not None


def test_stopping_the_server_interrupts_its_running_scans(
    tmp_path: Path, database_url: str
) -> None:
    settings = load_settings(data_dir=tmp_path / "stop", database_url=database_url)
    with TestClient(create_app(settings, scan_parsers=LOOPING)) as client:
        source_id = _source(client)
        _upload(client, source_id, build(("a.sql", SQL)))
        scan_id = _wait(client, _scan(client, source_id)["id"], {"running"})["id"]
    # The server stopped: the scan process was killed and the scan recorded as interrupted.
    with TestClient(create_app(settings)) as client:
        scan = client.get(f"/api/v1/scans/{scan_id}").json()
    assert (scan["status"], scan["error_code"]) == ("failed", "SCAN_INTERRUPTED")


def test_the_scans_of_a_project_are_listed(client: TestClient) -> None:
    source_id = _source(client)
    other = _source(client, name="other")
    _upload(client, source_id, build(("a.sql", SQL)))
    _upload(client, other, build(("a.sql", SQL)))
    mine = [_scan(client, source_id)["id"] for _ in range(3)]
    _scan(client, other)
    project_id = client.get(f"/api/v1/sources/{source_id}").json()["project_id"]
    first = client.get(f"/api/v1/projects/{project_id}/scans", params={"limit": 2}).json()
    rest = client.get(
        f"/api/v1/projects/{project_id}/scans", params={"cursor": first["next_cursor"]}
    ).json()
    assert sorted(s["id"] for s in first["items"] + rest["items"]) == sorted(mine)
    assert rest["next_cursor"] is None
    assert client.get("/api/v1/projects/no-such-id/scans").status_code == 404
    for scan_id in mine:
        _wait(client, scan_id)


def test_a_truncated_log_is_marked(client: TestClient, settings: ServerSettings) -> None:
    source_id = _source(client)
    _upload(client, source_id, build(("a.sql", SQL)))
    scan_id = _wait(client, _scan(client, source_id)["id"])["id"]
    engine = create_db_engine(settings.resolved_database_url)
    try:
        with session_factory(engine)() as session:
            stored = session.get(Scan, scan_id)
            assert stored is not None
            stored.log_truncated = True
            session.commit()
    finally:
        engine.dispose()
    assert client.get(f"/api/v1/scans/{scan_id}").json()["log_truncated"] is True
    assert client.get(f"/api/v1/scans/{scan_id}/log").headers["x-log-truncated"] == "true"
