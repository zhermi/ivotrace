from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest
from fastapi import Query
from fastapi.testclient import TestClient
from sqlalchemy import text

from ivotrace import __version__
from ivotrace.server import missing_server_modules
from ivotrace.server.app import create_app
from ivotrace.server.db import migrate
from ivotrace.server.errors import ApiError
from ivotrace.server.services import errors
from ivotrace.server.settings import ServerSettings


def _error(response: Any) -> dict[str, Any]:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    error: dict[str, Any] = body["error"]
    return error


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_openapi_and_docs_are_served(client: TestClient) -> None:
    spec = client.get("/api/v1/openapi.json").json()
    assert spec["info"]["version"] == __version__
    assert spec["paths"]["/api/v1/health"]["get"]["operationId"] == "get_health"
    assert client.get("/docs").status_code == 200


def test_unknown_route_uses_the_error_format(client: TestClient) -> None:
    response = client.get("/api/v1/nothing-here")
    assert response.status_code == 404
    assert _error(response) == {"code": "NOT_FOUND", "message": "not found", "details": {}}


def test_wrong_method_uses_the_error_format(client: TestClient) -> None:
    response = client.post("/api/v1/health")
    assert response.status_code == 405
    assert _error(response)["code"] == "METHOD_NOT_ALLOWED"


def _app_with_test_routes(settings: ServerSettings) -> TestClient:
    app = create_app(settings)

    @app.get("/api/v1/_test/items")
    def items(limit: int = Query(ge=1, le=10)) -> dict[str, int]:
        return {"limit": limit}

    @app.get("/api/v1/_test/api-error")
    def api_error() -> None:
        raise ApiError(409, "THING_TAKEN", "the thing is taken", {"name": "x"})

    @app.get("/api/v1/_test/service-error/{family}")
    def service_error(family: str) -> None:
        kinds: dict[str, type[errors.ServiceError]] = {
            "not-found": errors.NotFoundError,
            "conflict": errors.ConflictError,
            "invalid": errors.InvalidRequestError,
            "too-large": errors.TooLargeError,
        }

        class ThingError(kinds[family]):  # type: ignore[valid-type,misc]
            code = "THING_ERROR"

        raise ThingError("the thing failed", thing="x")

    @app.get("/api/v1/_test/crash")
    def crash() -> None:
        raise RuntimeError("secret path C:/private/db.sqlite")

    return TestClient(app, raise_server_exceptions=False)


def test_validation_errors_use_the_error_format_without_echoing_input(
    settings: ServerSettings,
) -> None:
    with _app_with_test_routes(settings) as client:
        response = client.get("/api/v1/_test/items", params={"limit": "s3cr3t-value"})
    assert response.status_code == 422
    error = _error(response)
    assert error["code"] == "VALIDATION_ERROR"
    [problem] = error["details"]["errors"]
    assert problem["location"] == ["query", "limit"]
    assert problem["type"] == "int_parsing"
    assert "s3cr3t-value" not in response.text


def test_api_errors_keep_their_code_and_details(settings: ServerSettings) -> None:
    with _app_with_test_routes(settings) as client:
        response = client.get("/api/v1/_test/api-error")
    assert response.status_code == 409
    assert _error(response) == {
        "code": "THING_TAKEN",
        "message": "the thing is taken",
        "details": {"name": "x"},
    }


@pytest.mark.parametrize(
    ("family", "status"),
    [("not-found", 404), ("conflict", 409), ("invalid", 400), ("too-large", 413)],
)
def test_service_errors_get_their_status_code(
    settings: ServerSettings, family: str, status: int
) -> None:
    with _app_with_test_routes(settings) as client:
        response = client.get(f"/api/v1/_test/service-error/{family}")
    assert response.status_code == status
    assert _error(response) == {
        "code": "THING_ERROR",
        "message": "the thing failed",
        "details": {"thing": "x"},
    }


def test_unexpected_errors_do_not_leak_details(settings: ServerSettings) -> None:
    with _app_with_test_routes(settings) as client:
        response = client.get("/api/v1/_test/crash")
    assert response.status_code == 500
    assert _error(response)["code"] == "INTERNAL_ERROR"
    assert "private" not in response.text


def test_the_server_extra_is_detected() -> None:
    assert missing_server_modules() == []
    blocker = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in {'fastapi', 'uvicorn'}:\n"
        "            raise ModuleNotFoundError(name)\n"
        "sys.meta_path.insert(0, Block())\n"
        "from ivotrace.server import missing_server_modules\n"
        "print(missing_server_modules())\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", blocker], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "['fastapi', 'uvicorn']"


def test_the_engine_and_the_cli_never_import_the_server_dependencies() -> None:
    code = (
        "import sys\n"
        "import ivotrace.cli, ivotrace.scanner, ivotrace.server\n"
        "heavy = {'fastapi', 'starlette', 'uvicorn', 'sqlalchemy', 'alembic',"
        " 'pydantic_settings', 'psycopg'}\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in heavy))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_ready(client: TestClient) -> None:
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ok",
        "schema_revision": migrate.head_revision(),
    }


def test_not_ready_when_the_schema_is_behind(client: TestClient) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM alembic_version"))
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    error = _error(response)
    assert error["code"] == "NOT_READY"
    assert error["details"] == {"current": None, "expected": migrate.head_revision()}


def test_the_server_migrates_its_database_at_startup(settings: ServerSettings) -> None:
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/ready").status_code == 200
    with TestClient(create_app(settings)) as client:  # second start: nothing to migrate
        assert client.get("/api/v1/ready").status_code == 200
