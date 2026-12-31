"""IvoTrace server: REST API over the core library (ADR 0008).

The server needs the ``server`` extra (``pip install "ivotrace[server]"``).
This package's ``__init__`` imports nothing from it, so that the CLI can check
whether the extra is installed before importing the server modules.
"""

from __future__ import annotations

import importlib.util

SERVER_EXTRA_HINT = 'the server needs extra packages: pip install "ivotrace[server]"'
_SERVER_MODULES = ("fastapi", "uvicorn", "sqlalchemy", "alembic", "pydantic_settings", "psutil")


def missing_server_modules() -> list[str]:
    """Return the server dependencies that are not installed (empty when all are)."""
    missing = []
    for name in _SERVER_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(name)
    return missing
