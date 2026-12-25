"""Access level declared by every route.

Every route of the API declares who may call it with ``require(...)``. A
test lists all routes and fails when one has no declaration, so a new route
cannot be exposed by accident. Until accounts exist (phase C), there are
only two levels; the server then listens on the local machine only, unless
the administrator passes ``--unsafe-no-auth`` (ADR 0008).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts

ACCESS_ATTRIBUTE = "ivotrace_access"


class Access(StrEnum):
    """Who may call a route."""

    PUBLIC = "public"
    """Anyone, now and later: liveness and readiness probes."""
    LOCAL = "local"
    """Anyone who can reach the server, until authentication replaces it with roles."""


def require(access: Access) -> Any:
    """Dependency that declares the access level of a route."""

    def check_access() -> None:
        # Nothing to check before authentication exists; the declaration is
        # what matters, and phase C turns it into a real check.
        return None

    setattr(check_access, ACCESS_ATTRIBUTE, access)
    return Depends(check_access)


def declared_access(route: APIRoute) -> list[Access]:
    """Access levels declared on ``route`` (normally exactly one)."""
    found: list[Access] = []

    def visit(dependencies: list[Any]) -> None:
        for dependency in dependencies:
            call: Callable[..., Any] | None = dependency.call
            access = getattr(call, ACCESS_ATTRIBUTE, None)
            if isinstance(access, Access):
                found.append(access)
            visit(dependency.dependencies)

    visit(route.dependant.dependencies)
    return found


@dataclass(frozen=True)
class RouteInfo:
    """A route of the application, with its full path."""

    path: str
    methods: frozenset[str]
    route: APIRoute

    @property
    def access(self) -> list[Access]:
        """Access levels declared on the route."""
        return declared_access(self.route)


def api_routes(app: FastAPI) -> Iterator[RouteInfo]:
    """Every API route of ``app``, including those of included routers."""
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if isinstance(route, APIRoute):
            yield RouteInfo(
                path=str(context.path), methods=frozenset(context.methods or ()), route=route
            )
