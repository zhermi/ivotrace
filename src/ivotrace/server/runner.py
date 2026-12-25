"""Start the server and migrate its database, for ``ivotrace serve`` and ``ivotrace db``.

Errors are raised as :class:`ServerStartError` with a message for the
person at the terminal; the CLI turns them into an exit code.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path

from ivotrace import __version__
from ivotrace.server.db import migrate
from ivotrace.server.db.migrate import DatabaseTooNewError, SchemaState
from ivotrace.server.db.session import create_db_engine
from ivotrace.server.instance import InstanceLock, InstanceLockedError
from ivotrace.server.settings import ENV_PREFIX, ServerSettings

logger = logging.getLogger(__name__)

UNSAFE_WARNING = (
    "WARNING: the server listens on {host} without authentication: anyone who can reach "
    "this address can read and change every project. Use it only on a trusted, isolated network."
)


class ServerStartError(RuntimeError):
    """The server cannot start; the message says why and what to do."""


class UnsafeHostError(ServerStartError):
    """A non-local address was requested without ``--unsafe-no-auth``."""


def is_local_host(host: str) -> bool:
    """Whether ``host`` only accepts connections from this machine.

    Host names other than ``localhost`` count as non-local: they may resolve
    to any address.
    """
    if host.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_host(settings: ServerSettings) -> str | None:
    """Apply the network policy of ADR 0008; return a warning to print, if any."""
    if is_local_host(settings.host):
        return None
    if not settings.unsafe_no_auth:
        raise UnsafeHostError(
            f"refusing to listen on {settings.host}: the server has no authentication yet, so "
            "anyone on the network could read and change your projects. Keep the default "
            "address (127.0.0.1), or pass --unsafe-no-auth to accept this risk."
        )
    return UNSAFE_WARNING.format(host=settings.host)


def prepare_instance(settings: ServerSettings) -> SchemaState:
    """Lock the instance directory, bring the database schema up to date, then unlock."""
    try:
        with InstanceLock(settings.data_dir):
            engine = create_db_engine(settings.resolved_database_url)
            try:
                return migrate.upgrade(engine)
            finally:
                engine.dispose()
    except (InstanceLockedError, DatabaseTooNewError) as exc:
        raise ServerStartError(str(exc)) from None
    except OSError as exc:
        raise ServerStartError(
            f"cannot use the instance directory {settings.data_dir}: {exc.strerror or exc}"
        ) from None
    except Exception as exc:
        # Database errors carry the URL in their text; never print the password.
        logger.debug("database error", exc_info=True)
        raise ServerStartError(
            f"cannot open the database {settings.display_database_url}: "
            f"{type(exc).__name__}. Check the database URL and that the server is running; "
            "use -v for details."
        ) from None


def banner(settings: ServerSettings) -> str:
    """Message printed when the server starts."""
    url = f"http://{settings.host}:{settings.port}"
    return (
        f"IvoTrace {__version__} server on {url} (API documentation: {url}/docs)\n"
        f"instance: {settings.data_dir}\n"
        f"database: {settings.display_database_url}"
    )


def run_server(settings: ServerSettings, *, reload: bool, log_level: str) -> None:
    """Run Uvicorn until it is stopped (Ctrl+C)."""
    import uvicorn

    if reload:
        # Reloading needs an import string: the child process rebuilds the
        # settings from the environment, so pass on what the options changed.
        os.environ[f"{ENV_PREFIX}DATA_DIR"] = str(settings.data_dir)
        os.environ[f"{ENV_PREFIX}HOST"] = settings.host
        os.environ[f"{ENV_PREFIX}PORT"] = str(settings.port)
        os.environ[f"{ENV_PREFIX}UNSAFE_NO_AUTH"] = "true" if settings.unsafe_no_auth else "false"
        uvicorn.run(
            "ivotrace.server.app:create_app_from_environment",
            factory=True,
            host=settings.host,
            port=settings.port,
            log_level=log_level,
            reload=True,
            reload_dirs=[str(Path(__file__).resolve().parent.parent)],
        )
        return
    from ivotrace.server.app import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level=log_level)
