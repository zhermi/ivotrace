"""Alembic environment: migrations run on the engine passed by ``db.migrate``."""

from __future__ import annotations

from alembic import context
from sqlalchemy import Engine

from ivotrace.server.db import models  # noqa: F401  (registers the tables)
from ivotrace.server.db.base import Base

engine = context.config.attributes.get("engine")
if not isinstance(engine, Engine):
    raise RuntimeError("run migrations through ivotrace.server.db.migrate, not the alembic CLI")

with engine.begin() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        # SQLite cannot alter most constraints in place; batch mode recreates the table.
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()
