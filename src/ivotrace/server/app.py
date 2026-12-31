"""Application factory: ``create_app(settings)`` wires the API, the lock and the database."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ivotrace import __version__
from ivotrace.server import api
from ivotrace.server.db import migrate
from ivotrace.server.db.session import create_db_engine, session_factory
from ivotrace.server.errors import install_error_handlers
from ivotrace.server.instance import InstanceLock
from ivotrace.server.services.archives import clear_uploads
from ivotrace.server.settings import ServerSettings


def create_app(settings: ServerSettings) -> FastAPI:
    """Build the FastAPI application for one instance.

    When the application starts, it takes the instance lock (a second server
    on the same directory fails), connects to the database and applies the
    pending migrations (ADR 0008). Everything is released when it stops.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with InstanceLock(settings.data_dir):
            engine = create_db_engine(settings.resolved_database_url)
            try:
                migrate.upgrade(engine)
                clear_uploads(settings.data_dir)
                app.state.engine = engine
                app.state.sessions = session_factory(engine)
                yield
            finally:
                engine.dispose()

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


def create_app_from_environment() -> FastAPI:
    """Application built from ``IVOTRACE_*`` variables and ``config.toml`` (for ``--reload``)."""
    from ivotrace.server.settings import load_settings

    return create_app(load_settings())
