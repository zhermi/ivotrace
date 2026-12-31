"""Uploading archives to a source through the API."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ivotrace.server.app import create_app
from ivotrace.server.services.archives import archive_dir, upload_dir
from ivotrace.server.settings import ServerSettings, load_settings
from tests.server.test_archives import SQL, build

ZIP = {"Content-Type": "application/zip"}


def _source(client: TestClient, project: str = "warehouse") -> str:
    project_id = client.post("/api/v1/projects", json={"name": project}).json()["id"]
    response = client.post(f"/api/v1/projects/{project_id}/sources", json={"name": "sql"})
    assert response.status_code == 201, response.text
    source_id: str = response.json()["id"]
    return source_id


def _upload(client: TestClient, source_id: str, data: bytes, **headers: str) -> Any:
    return client.post(
        f"/api/v1/sources/{source_id}/upload", content=data, headers={**ZIP, **headers}
    )


def _stored(settings: ServerSettings, source_id: str) -> list[str]:
    folder = archive_dir(settings.data_dir, source_id)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def _receiving(settings: ServerSettings) -> list[Path]:
    folder = upload_dir(settings.data_dir)
    return list(folder.iterdir()) if folder.exists() else []


def test_upload_keeps_each_archive_once(client: TestClient, settings: ServerSettings) -> None:
    source_id = _source(client)
    first = build(("etl/load.sql", SQL), ("etl/report.sql", SQL))
    second = build(("etl/load.sql", SQL * 2))

    response = _upload(client, source_id, first)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["sha256"] == hashlib.sha256(first).hexdigest()
    assert (created["size"], created["file_count"], created["extracted_size"]) == (
        len(first),
        2,
        2 * len(SQL),
    )
    assert created["created_at"] == created["uploaded_at"]

    assert _upload(client, source_id, second).status_code == 201
    again = _upload(client, source_id, first)
    assert again.status_code == 200  # already kept
    assert again.json()["sha256"] == created["sha256"]
    assert again.json()["created_at"] == created["created_at"]
    assert again.json()["uploaded_at"] >= created["uploaded_at"]

    shas = sorted(hashlib.sha256(d).hexdigest() for d in (first, second))
    assert _stored(settings, source_id) == [f"{sha}.zip" for sha in shas]
    assert (
        archive_dir(settings.data_dir, source_id) / f"{created['sha256']}.zip"
    ).read_bytes() == first
    assert _receiving(settings) == []

    listed = client.get(f"/api/v1/sources/{source_id}/archives", params={"limit": 1}).json()
    assert [a["sha256"] for a in listed["items"]] == [created["sha256"]]  # by first upload
    rest = client.get(
        f"/api/v1/sources/{source_id}/archives", params={"cursor": listed["next_cursor"]}
    ).json()
    assert [a["sha256"] for a in rest["items"]] == [hashlib.sha256(second).hexdigest()]
    assert rest["next_cursor"] is None


@pytest.mark.parametrize(
    "content_type", ["application/x-zip-compressed", "application/octet-stream"]
)
def test_other_zip_content_types_are_accepted(client: TestClient, content_type: str) -> None:
    source_id = _source(client)
    response = _upload(client, source_id, build(("a.sql", SQL)), **{"Content-Type": content_type})
    assert response.status_code == 201


def test_a_refused_archive_leaves_nothing_behind(
    client: TestClient, settings: ServerSettings
) -> None:
    source_id = _source(client)
    response = _upload(client, source_id, build(("ok.sql", SQL), ("../evil.sql", SQL)))
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "ARCHIVE_INVALID"
    assert error["details"] == {
        "reason": "the path contains an empty, '.' or '..' segment",
        "entry": "../evil.sql",
    }
    assert _stored(settings, source_id) == []
    assert _receiving(settings) == []
    listed = client.get(f"/api/v1/sources/{source_id}/archives").json()
    assert listed["items"] == []


def test_not_a_zip(client: TestClient) -> None:
    response = _upload(client, _source(client), b"SELECT 1;")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ARCHIVE_INVALID"


def test_the_body_must_be_a_zip(client: TestClient) -> None:
    source_id = _source(client)
    for headers in (
        {"Content-Type": "multipart/form-data; boundary=x"},
        {"Content-Type": "text/plain"},
    ):
        response = client.post(f"/api/v1/sources/{source_id}/upload", content=b"x", headers=headers)
        assert response.status_code == 415
        assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_unknown_source(client: TestClient, settings: ServerSettings) -> None:
    response = _upload(client, "no-such-id", build(("a.sql", SQL)))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SOURCE_NOT_FOUND"
    assert client.get("/api/v1/sources/no-such-id/archives").status_code == 404
    assert _receiving(settings) == []


@pytest.fixture
def small_client(tmp_path: Path, database_url: str) -> Iterator[tuple[TestClient, ServerSettings]]:
    settings = load_settings(
        data_dir=tmp_path / "small", database_url=database_url, max_upload_size=2000
    )
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client, settings


def test_an_archive_over_the_upload_limit(small_client: tuple[TestClient, ServerSettings]) -> None:
    client, settings = small_client
    source_id = _source(client)
    noise = b"".join(hashlib.sha256(str(i).encode()).digest() for i in range(200))
    big = build(("big.sql", noise))  # incompressible
    assert len(big) > 2000
    response = _upload(client, source_id, big)
    assert response.status_code == 413
    assert response.json()["error"]["details"] == {"limit": "max_upload_size", "value": 2000}

    def chunks() -> Iterator[bytes]:  # no Content-Length: the limit is checked while reading
        for start in range(0, len(big), 500):
            yield big[start : start + 500]

    streamed = client.post(f"/api/v1/sources/{source_id}/upload", content=chunks(), headers=ZIP)
    assert streamed.status_code == 413
    assert _stored(settings, source_id) == []
    assert _receiving(settings) == []


def test_deleting_a_source_or_a_project_deletes_its_archive_files(
    client: TestClient, settings: ServerSettings
) -> None:
    kept, removed = _source(client, "kept"), _source(client, "removed")
    for source_id in (kept, removed):
        assert _upload(client, source_id, build(("a.sql", SQL))).status_code == 201
    assert client.delete(f"/api/v1/sources/{removed}").status_code == 204
    assert not archive_dir(settings.data_dir, removed).exists()
    assert _stored(settings, kept) != []

    project_id = client.get(f"/api/v1/sources/{kept}").json()["project_id"]
    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 204
    assert not archive_dir(settings.data_dir, kept).exists()


def test_interrupted_uploads_are_removed_at_startup(settings: ServerSettings) -> None:
    folder = upload_dir(settings.data_dir)
    folder.mkdir(parents=True)
    (folder / "left-over.part").write_bytes(b"half an archive")
    with TestClient(create_app(settings)):
        assert not folder.exists()


def test_the_upload_body_is_documented_as_a_binary_zip(client: TestClient) -> None:
    operation = client.get("/api/v1/openapi.json").json()["paths"][
        "/api/v1/sources/{source_id}/upload"
    ]["post"]
    assert operation["requestBody"]["content"] == {
        "application/zip": {"schema": {"type": "string", "format": "binary"}}
    }
    assert {"200", "201", "400", "404", "413", "415"} <= set(operation["responses"])
