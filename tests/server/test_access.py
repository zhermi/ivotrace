from __future__ import annotations

from fastapi.routing import APIRoute

from ivotrace.server.app import create_app
from ivotrace.server.security.access import Access, RouteInfo, api_routes, require
from ivotrace.server.settings import ServerSettings

# Routes added by FastAPI itself; they serve documentation, not data.
FRAMEWORK_ROUTES = {"/api/v1/openapi.json", "/docs", "/docs/oauth2-redirect"}


def _routes(settings: ServerSettings) -> list[RouteInfo]:
    return list(api_routes(create_app(settings)))


def test_every_route_declares_exactly_one_access_level(settings: ServerSettings) -> None:
    routes = _routes(settings)
    assert len(routes) >= 7
    undeclared = [f"{sorted(r.methods)} {r.path}" for r in routes if len(r.access) != 1]
    assert undeclared == [], "routes without exactly one require(...)"


def test_every_route_has_an_explicit_unique_operation_id(settings: ServerSettings) -> None:
    ids = [r.route.operation_id for r in _routes(settings)]
    assert None not in ids
    assert len(ids) == len(set(ids))


def test_the_inventory_detects_a_route_without_declaration(settings: ServerSettings) -> None:
    app = create_app(settings)

    @app.get("/api/v1/forgotten", operation_id="forgotten")
    def forgotten() -> None: ...

    @app.get("/api/v1/declared", operation_id="declared", dependencies=[require(Access.LOCAL)])
    def declared() -> None: ...

    access = {r.path: r.access for r in api_routes(app)}
    assert access["/api/v1/forgotten"] == []
    assert access["/api/v1/declared"] == [Access.LOCAL]


def test_access_levels_of_the_current_routes(settings: ServerSettings) -> None:
    levels = {(m, r.path): r.access[0] for r in _routes(settings) for m in r.methods}
    public = {key for key, level in levels.items() if level is Access.PUBLIC}
    assert public == {("GET", "/api/v1/health"), ("GET", "/api/v1/ready")}
    assert all(level is Access.LOCAL for key, level in levels.items() if key not in public)


def test_only_framework_routes_are_not_api_routes(settings: ServerSettings) -> None:
    app = create_app(settings)
    api = {r.path for r in api_routes(app)}
    others = {getattr(r, "path", None) for r in app.routes if not isinstance(r, APIRoute)}
    assert others - {None} == FRAMEWORK_ROUTES
    assert api.isdisjoint(FRAMEWORK_ROUTES)


def test_documented_errors_use_the_api_error_format(settings: ServerSettings) -> None:
    document = create_app(settings).openapi()
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            for status, response in operation["responses"].items():
                if status.startswith(("4", "5")):
                    schema = response["content"]["application/json"]["schema"]
                    assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (
                        f"{method.upper()} {path} {status}"
                    )
    assert "HTTPValidationError" not in document["components"]["schemas"]
