"""Application factory: ``create_app(settings)`` wires the API and the instance lock."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ivotrace import __version__
from ivotrace.server import api
from ivotrace.server.errors import install_error_handlers
from ivotrace.server.instance import InstanceLock
from ivotrace.server.settings import ServerSettings


def create_app(settings: ServerSettings) -> FastAPI:
    """Build the FastAPI application for one instance.

    The instance lock is taken when the application starts and released when
    it stops, so a second server on the same directory fails at startup.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with InstanceLock(settings.data_dir):
            yield

    app = FastAPI(
        title="IvoTrace",
        version=__version__,
        summary="Column-level data lineage from your code.",
        openapi_url=f"{api.API_PREFIX}/openapi.json",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    install_error_handlers(app)
    app.include_router(api.router, prefix=api.API_PREFIX)
    return app
