"""Scan jobs and uploaded archives (ADR 0009).

Adds the ``source_archives`` table, renames ``scans.source_commit`` to
``revision`` and adds the scan fields that jobs need: frozen options, a
truncation mark for the log and a stable error code.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_archives",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("extracted_size", sa.BigInteger(), nullable=False),
        sa.Column("file_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_source_archives_source_id_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_archives")),
        sa.UniqueConstraint(
            "source_id", "sha256", name=op.f("uq_source_archives_source_id_sha256")
        ),
    )
    op.create_index(
        op.f("ix_source_archives_source_id_created_at_id"),
        "source_archives",
        ["source_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sources_project_id_created_at_id"),
        "sources",
        ["project_id", "created_at", "id"],
        unique=False,
    )

    # Existing rows get a value through a server default, which is then
    # dropped: the application always sets these columns itself.
    with op.batch_alter_table("scans") as batch:
        batch.alter_column(
            "source_commit",
            new_column_name="revision",
            existing_type=sa.String(length=64),
            existing_nullable=True,
        )
        batch.add_column(
            sa.Column("options", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch.add_column(
            sa.Column("log_truncated", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("error_code", sa.String(length=32), nullable=True))
    with op.batch_alter_table("scans") as batch:
        batch.alter_column("options", server_default=None, existing_type=sa.JSON())
        batch.alter_column("log_truncated", server_default=None, existing_type=sa.Boolean())


def downgrade() -> None:
    # Migrations are not reversible (ADR 0008): restore a backup instead.
    raise NotImplementedError("downgrade is not supported; restore a backup")
