"""Alembic migrations, run from code: no ``alembic.ini`` is needed.

The migration scripts ship inside the package (``db/migrations``), so an
installed wheel can create and upgrade its database.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

MIGRATIONS = Path(__file__).resolve().parent / "migrations"

logger = logging.getLogger(__name__)


class DatabaseTooNewError(RuntimeError):
    """The database was created or upgraded by a newer IvoTrace."""


@dataclass(frozen=True)
class SchemaState:
    """Revision of the database compared with the revision of this IvoTrace."""

    current: str | None
    head: str

    @property
    def up_to_date(self) -> bool:
        """Whether no migration is pending."""
        return self.current == self.head


def _config(engine: Engine | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    if engine is not None:
        config.attributes["engine"] = engine
    return config


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(_config())


def head_revision() -> str:
    """Latest schema revision shipped with this IvoTrace."""
    head = _script().get_current_head()
    assert head is not None, "the package ships no migration"
    return head


def schema_state(engine: Engine) -> SchemaState:
    """Read the database revision; raise :class:`DatabaseTooNewError` if it is unknown here."""
    script = _script()
    head = head_revision()
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()
    if current is not None and current not in {rev.revision for rev in script.walk_revisions()}:
        raise DatabaseTooNewError(
            f"the database is at revision {current}, which this IvoTrace does not know: "
            "it was upgraded by a newer version. Install that version, or restore a backup."
        )
    return SchemaState(current=current, head=head)


def upgrade(engine: Engine, revision: str = "head") -> SchemaState:
    """Apply pending migrations up to ``revision`` (the latest by default); return the new state.

    Only tests stop at an older revision, to check that a migration keeps existing data.
    """
    before = schema_state(engine)
    target = before.head if revision == "head" else revision
    if before.current != target:
        logger.info(
            "upgrading the database schema from %s to %s", before.current or "empty", target
        )
        command.upgrade(_config(engine), target)
    return schema_state(engine)
