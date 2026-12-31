from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ivotrace.scanner import scan
from ivotrace.server.db.models import GraphSnapshot, Scan, Source, SourceKind
from ivotrace.server.services import projects, sources
from ivotrace.server.services.graphs import store_graph
from tests.conftest import CORPUS_SQL

PROJECTS = "/api/v1/projects"


def _project(client: TestClient, name: str = "warehouse") -> str:
    response = client.post(PROJECTS, json={"name": name})
    assert response.status_code == 201, response.text
    project_id: str = response.json()["id"]
    return project_id


def _source(client: TestClient, project_id: str, **body: Any) -> dict[str, Any]:
    response = client.post(f"{PROJECTS}/{project_id}/sources", json={"name": "sql", **body})
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def _error(response: Any) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return error


def test_create_get_update_delete(client: TestClient) -> None:
    project_id = _project(client)
    created = _source(
        client,
        project_id,
        config={"dialect": "PostgreSQL", "include": ["etl/**/*.sql"], "encoding": "LATIN-1"},
    )
    assert created["project_id"] == project_id
    assert created["kind"] == "upload"
    assert created["config"] == {
        "dialect": "postgres",  # canonical names
        "include": ["etl/**/*.sql"],
        "exclude": [],
        "encoding": "iso8859-1",
        "namespace": None,
        "schema_file": None,
    }

    url = f"/api/v1/sources/{created['id']}"
    assert client.get(url).json() == created

    response = client.patch(url, json={"config": {"schema_file": "catalog/schema.yml"}})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == "sql"  # omitted, kept
    assert updated["config"]["schema_file"] == "catalog/schema.yml"
    assert updated["config"]["dialect"] is None  # the configuration is replaced as a whole
    assert updated["updated_at"] >= created["updated_at"]

    response = client.patch(url, json={"name": "  renamed  "})
    assert response.json()["name"] == "renamed"
    assert response.json()["config"] == updated["config"]

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_names_are_unique_within_a_project_only(client: TestClient) -> None:
    first, second = _project(client, "first"), _project(client, "second")
    _source(client, first)
    response = client.post(f"{PROJECTS}/{first}/sources", json={"name": " sql "})
    assert response.status_code == 409
    assert _error(response) == {
        "code": "SOURCE_NAME_TAKEN",
        "message": "the project already has a source named 'sql'",
        "details": {"project_id": first, "name": "sql"},
    }
    _source(client, second)  # the same name in another project


def test_renaming_to_a_used_name_is_refused(client: TestClient) -> None:
    project_id = _project(client)
    first = _source(client, project_id, name="first")
    _source(client, project_id, name="second")
    url = f"/api/v1/sources/{first['id']}"
    response = client.patch(url, json={"name": "second"})
    assert response.status_code == 409
    assert _error(response)["code"] == "SOURCE_NAME_TAKEN"
    assert client.patch(url, json={"name": "first"}).status_code == 200


def test_git_sources_are_not_supported_yet(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(f"{PROJECTS}/{project_id}/sources", json={"name": "s", "kind": "git"})
    assert response.status_code == 400
    assert _error(response) == {
        "code": "SOURCE_KIND_NOT_SUPPORTED",
        "message": "sources of kind 'git' are not supported yet; supported: upload",
        "details": {"kind": "git"},
    }


@pytest.mark.parametrize(
    "body",
    [
        {"name": "s", "kind": "ftp"},
        {"name": "s", "config": {"recursive": True}},  # unknown option
        {"name": "s", "config": {"dialect": "cobol"}},
        {"name": "s", "config": {"encoding": "no-such-codec"}},
        {"name": "s", "config": {"include": [""]}},
        {"name": "s", "config": {"include": ["*.sql"] * 101}},
        {"name": "s", "config": {"schema_file": "../outside.yml"}},
        {"name": "s", "config": {"schema_file": "/etc/schema.yml"}},
        {"name": "s", "config": {"schema_file": "C:/schema.yml"}},
        {"name": "s", "config": {"schema_file": "catalog\\schema.yml"}},
        {"name": "s", "config": {"schema_file": "catalog//schema.yml"}},
        {"name": "s", "config": {"schema_file": "./schema.yml"}},
        {"name": "   "},
        {"name": "s", "project_id": "other"},
    ],
)
def test_invalid_sources_are_refused(client: TestClient, body: dict[str, Any]) -> None:
    project_id = _project(client)
    response = client.post(f"{PROJECTS}/{project_id}/sources", json=body)
    assert response.status_code == 422, response.text
    assert _error(response)["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("body", [{"name": None}, {"config": None}, {"kind": "upload"}])
def test_invalid_updates_are_refused(client: TestClient, body: dict[str, Any]) -> None:
    source = _source(client, _project(client))
    response = client.patch(f"/api/v1/sources/{source['id']}", json=body)
    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("method", ["get", "post"])
def test_unknown_project(client: TestClient, method: str) -> None:
    kwargs: dict[str, Any] = {"json": {"name": "s"}} if method == "post" else {}
    response = getattr(client, method)(f"{PROJECTS}/no-such-id/sources", **kwargs)
    assert response.status_code == 404
    assert _error(response)["code"] == "PROJECT_NOT_FOUND"


@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_unknown_source(client: TestClient, method: str) -> None:
    kwargs: dict[str, Any] = {"json": {"name": "x"}} if method == "patch" else {}
    response = getattr(client, method)("/api/v1/sources/no-such-id", **kwargs)
    assert response.status_code == 404
    assert _error(response) == {
        "code": "SOURCE_NOT_FOUND",
        "message": "source no-such-id does not exist",
        "details": {"source_id": "no-such-id"},
    }


def test_pagination_lists_only_the_project_sources(client: TestClient) -> None:
    project_id, other = _project(client, "p"), _project(client, "other")
    _source(client, other, name="not mine")
    created = [_source(client, project_id, name=f"s{i:02}")["id"] for i in range(7)]
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        response = client.get(f"{PROJECTS}/{project_id}/sources", params=params)
        assert response.status_code == 200
        page = response.json()
        seen.extend(item["id"] for item in page["items"])
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert sorted(seen) == sorted(created)
    assert len(seen) == len(set(seen))
    bad = client.get(f"{PROJECTS}/{project_id}/sources", params={"cursor": "garbage"})
    assert _error(bad)["code"] == "INVALID_CURSOR"


def test_deleting_a_source_deletes_its_scans_and_graphs(
    client: TestClient, session: Session
) -> None:
    project = projects.create_project(session, "p")
    kept = sources.create_source(session, project.id, "kept")
    removed = sources.create_source(session, project.id, "removed")
    scans = [Scan(source_id=kept.id), Scan(source_id=removed.id)]
    session.add_all(scans)
    session.commit()
    for item in scans:
        store_graph(session, item.id, scan(CORPUS_SQL / "joins"))
    session.commit()
    kept_scan, removed_scan = scans[0].id, scans[1].id

    assert client.delete(f"/api/v1/sources/{removed.id}").status_code == 204
    session.expunge_all()
    assert session.get(Source, removed.id) is None
    assert session.get(Scan, removed_scan) is None
    assert session.get(GraphSnapshot, removed_scan) is None
    assert session.get(GraphSnapshot, kept_scan) is not None


def test_deleting_a_project_deletes_its_sources(client: TestClient, session: Session) -> None:
    project = projects.create_project(session, "p")
    source = sources.create_source(session, project.id, "sql")
    assert client.delete(f"{PROJECTS}/{project.id}").status_code == 204
    session.expunge_all()
    assert session.get(Source, source.id) is None


def test_service_errors(session: Session) -> None:
    with pytest.raises(sources.SourceNotFoundError):
        sources.get_source(session, "missing")
    with pytest.raises(projects.ProjectNotFoundError):
        sources.create_source(session, "missing", "s")
    project = projects.create_project(session, "p")
    with pytest.raises(sources.SourceKindNotSupportedError):
        sources.create_source(session, project.id, "s", SourceKind.GIT)
    source = sources.create_source(session, project.id, "s")
    with pytest.raises(sources.SourceNameTakenError):
        sources.create_source(session, project.id, "s")
    with pytest.raises(ValueError, match="cannot update kind"):
        sources.update_source(session, source.id, {"kind": "git"})
