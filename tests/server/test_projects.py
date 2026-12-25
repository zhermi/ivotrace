from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ivotrace.scanner import scan
from ivotrace.server.db.models import GraphSnapshot, Project, Scan
from ivotrace.server.services import projects
from ivotrace.server.services.graphs import store_graph
from ivotrace.server.services.pagination import InvalidCursorError
from tests.conftest import CORPUS_SQL
from tests.server.conftest import make_scan

URL = "/api/v1/projects"


def _create(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post(URL, json={"name": "warehouse", **body})
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def test_create_get_update_delete(client: TestClient) -> None:
    created = _create(client, description="Nightly loads", default_dialect="PostgreSQL")
    assert created["name"] == "warehouse"
    assert created["description"] == "Nightly loads"
    assert created["default_dialect"] == "postgres"  # canonical name
    assert created["created_at"].endswith("Z") or created["created_at"].endswith("+00:00")

    url = f"{URL}/{created['id']}"
    assert client.get(url).json() == created

    response = client.patch(url, json={"description": "Hourly loads", "default_dialect": None})
    assert response.status_code == 200
    updated = response.json()
    assert updated["description"] == "Hourly loads"
    assert updated["default_dialect"] is None
    assert updated["name"] == "warehouse"  # omitted, kept
    assert updated["updated_at"] >= created["updated_at"]

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_names_are_trimmed_and_unique(client: TestClient) -> None:
    _create(client, name="  warehouse  ")
    response = client.post(URL, json={"name": "warehouse"})
    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "PROJECT_NAME_TAKEN",
        "message": "a project named 'warehouse' already exists",
        "details": {"name": "warehouse"},
    }


def test_renaming_to_a_used_name_is_refused(client: TestClient) -> None:
    first = _create(client, name="first")
    _create(client, name="second")
    response = client.patch(f"{URL}/{first['id']}", json={"name": "second"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PROJECT_NAME_TAKEN"
    response = client.patch(f"{URL}/{first['id']}", json={"name": "first"})
    assert response.status_code == 200  # its own name is not "taken"


@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_unknown_project(client: TestClient, method: str) -> None:
    kwargs: dict[str, Any] = {"json": {"description": "x"}} if method == "patch" else {}
    response = getattr(client, method)(f"{URL}/no-such-id", **kwargs)
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "PROJECT_NOT_FOUND",
        "message": "project no-such-id does not exist",
        "details": {"project_id": "no-such-id"},
    }


@pytest.mark.parametrize(
    ("body", "location"),
    [
        ({}, ["body", "name"]),
        ({"name": "   "}, ["body", "name"]),
        ({"name": "x" * 201}, ["body", "name"]),
        ({"name": "p", "default_dialect": "cobol-sql"}, ["body", "default_dialect"]),
        ({"name": "p", "owner": "me"}, ["body", "owner"]),
        ({"name": "p", "description": None}, ["body", "description"]),
    ],
)
def test_invalid_bodies(client: TestClient, body: dict[str, Any], location: list[str]) -> None:
    response = client.post(URL, json=body)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [e["location"] for e in error["details"]["errors"]] == [location]


@pytest.mark.parametrize("body", [{"name": None}, {"description": None}, {"id": "x"}])
def test_invalid_updates(client: TestClient, body: dict[str, Any]) -> None:
    project = _create(client)
    response = client.patch(f"{URL}/{project['id']}", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_pagination_returns_every_project_once(client: TestClient) -> None:
    names = {f"project {i:03d}" for i in range(120)}
    for name in sorted(names):
        _create(client, name=name)
    seen: list[str] = []
    keys: list[tuple[str, str]] = []
    pages = 0
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 50}
        if cursor:
            params["cursor"] = cursor
        page = client.get(URL, params=params).json()
        pages += 1
        seen.extend(p["name"] for p in page["items"])
        keys.extend((p["created_at"], p["id"]) for p in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert len(seen) == len(set(seen)) == 120
    assert set(seen) == names
    assert keys == sorted(keys)  # oldest first, then by id for identical timestamps


def test_default_page_size(client: TestClient) -> None:
    for i in range(51):
        _create(client, name=f"p{i}")
    page = client.get(URL).json()
    assert len(page["items"]) == 50
    assert page["next_cursor"] is not None


@pytest.mark.parametrize("limit", [0, 501, -1])
def test_page_size_limits(client: TestClient, limit: int) -> None:
    response = client.get(URL, params={"limit": limit})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("cursor", ["garbage", "W10", "WyJ4IiwgMV0"])
def test_invalid_cursors(client: TestClient, cursor: str) -> None:
    response = client.get(URL, params={"cursor": cursor})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_CURSOR"


def test_pagination_handles_identical_timestamps(session: Session) -> None:
    moment = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    for i in range(7):
        session.add(Project(name=f"same time {i}", created_at=moment))
    session.commit()
    seen: list[str] = []
    cursor = None
    while True:
        items, cursor = projects.list_projects(session, limit=3, cursor=cursor)
        seen.extend(p.id for p in items)
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 7
    assert seen == sorted(seen)


def test_projects_created_after_a_page_do_not_shift_it(session: Session) -> None:
    for i in range(4):
        session.add(Project(name=f"p{i}", created_at=datetime(2026, 12, 25, 12, i, tzinfo=UTC)))
    session.commit()
    first, cursor = projects.list_projects(session, limit=2)
    projects.create_project(session, "late")
    second, _ = projects.list_projects(session, limit=2, cursor=cursor)
    assert [p.name for p in first + list(second)] == ["p0", "p1", "p2", "p3"]


def test_service_errors(session: Session) -> None:
    with pytest.raises(projects.ProjectNotFoundError):
        projects.get_project(session, "missing")
    with pytest.raises(InvalidCursorError):
        projects.list_projects(session, limit=1, cursor="garbage")
    project = projects.create_project(session, "p")
    with pytest.raises(ValueError, match="cannot update id"):
        projects.update_project(session, project.id, {"id": "x"})


def test_deleting_a_project_through_the_api_deletes_its_scans(
    client: TestClient, session: Session
) -> None:
    stored = make_scan(session, "with a scan")
    store_graph(session, stored.id, scan(CORPUS_SQL / "joins"))
    session.commit()
    scan_id, project_id = stored.id, stored.source.project_id
    assert client.delete(f"{URL}/{project_id}").status_code == 204
    session.expunge_all()
    assert session.get(Scan, scan_id) is None
    assert session.get(GraphSnapshot, scan_id) is None
