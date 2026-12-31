"""Dependencies shared by the API routes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from ivotrace.server.settings import ServerSettings
from ivotrace.server.workers.dispatcher import Dispatcher


def get_engine(request: Request) -> Engine:
    """Database engine of the running instance."""
    engine: Engine = request.app.state.engine
    return engine


def get_session(request: Request) -> Iterator[Session]:
    """One database session per request; the route commits what it changes."""
    factory: sessionmaker[Session] = request.app.state.sessions
    with factory() as session:
        yield session


def get_settings(request: Request) -> ServerSettings:
    """Settings of the running instance."""
    settings: ServerSettings = request.app.state.settings
    return settings


def get_dispatcher(request: Request) -> Dispatcher:
    """Scan dispatcher of the running instance."""
    dispatcher: Dispatcher = request.app.state.dispatcher
    return dispatcher


EngineDep = Annotated[Engine, Depends(get_engine)]
DispatcherDep = Annotated[Dispatcher, Depends(get_dispatcher)]
SettingsDep = Annotated[ServerSettings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]
