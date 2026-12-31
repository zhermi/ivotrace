"""Tables of a server instance.

Projects own sources; a source keeps every archive uploaded to it and is
scanned many times; each successful scan stores its provenance graph twice:
in normalized ``graph_*`` tables for search and traversal, and as the
canonical ``lineage.json`` (gzip) for exports.
Graph tables keep the graph's own string ids and enum values as plain text:
the graph format allows new values, so they get no check constraints.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ivotrace.server.db.base import Base, BigId, UtcDateTime, new_id, utc_now

NAME_LENGTH = 200


class SourceKind(StrEnum):
    """Where the code of a source comes from."""

    UPLOAD = "upload"
    GIT = "git"


class ScanStatus(StrEnum):
    """Life cycle of a scan job: queued, running, then one final state."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


def _in(column: str, enum: type[StrEnum]) -> str:
    values = ", ".join(f"'{member.value}'" for member in enum)
    return f"{column} IN ({values})"


class Project(Base):
    """A set of sources analyzed together."""

    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    default_dialect: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)

    sources: Mapped[list[Source]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (Index(None, "created_at", "id"),)


class Source(Base):
    """Code to analyze: an uploaded archive or a Git repository."""

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(NAME_LENGTH))
    kind: Mapped[str] = mapped_column(String(16))
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Non-secret settings (URL, branch, sub-folder, patterns); secrets live elsewhere."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)

    project: Mapped[Project] = relationship(back_populates="sources")
    scans: Mapped[list[Scan]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )
    archives: Mapped[list[SourceArchive]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint("project_id", "name"),
        Index(None, "project_id", "created_at", "id"),
        CheckConstraint(_in("kind", SourceKind), name="kind"),
    )


class SourceArchive(Base):
    """An archive uploaded to a source; the file is ``archives/<source>/<sha256>.zip``.

    Every archive is kept (ADR 0009); uploading the same bytes again only
    updates ``uploaded_at``, which makes it the source's latest archive.
    """

    __tablename__ = "source_archives"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    """Size of the archive file, in bytes."""
    extracted_size: Mapped[int] = mapped_column(BigInteger)
    """Total size of its files once extracted, in bytes."""
    file_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    """First upload of these bytes."""
    uploaded_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    """Last upload of these bytes."""

    source: Mapped[Source] = relationship(back_populates="archives")

    __table_args__ = (
        UniqueConstraint("source_id", "sha256"),
        Index(None, "source_id", "created_at", "id"),
    )


class Scan(Base):
    """One analysis of a source."""

    __tablename__ = "scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16), default=ScanStatus.QUEUED.value)
    revision: Mapped[str | None] = mapped_column(String(64))
    """What was analyzed: the archive's SHA-256 for uploads, the commit for Git."""
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Effective scan options, frozen when the scan is queued."""
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    log: Mapped[str] = mapped_column(Text, default="")
    log_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    error_code: Mapped[str | None] = mapped_column(String(32))
    """Stable code of the failure, e.g. SCAN_TIMEOUT."""
    error: Mapped[str | None] = mapped_column(Text)

    source: Mapped[Source] = relationship(back_populates="scans")

    __table_args__ = (
        Index(None, "source_id", "created_at", "id"),
        CheckConstraint(_in("status", ScanStatus), name="status"),
    )


def _scan_fk() -> Mapped[str]:
    return mapped_column(
        ForeignKey("scans.id", ondelete="CASCADE"), primary_key=True, sort_order=-10
    )


class GraphSnapshot(Base):
    """The canonical ``lineage.json`` of a scan, compressed with gzip."""

    __tablename__ = "graph_snapshots"

    scan_id: Mapped[str] = _scan_fk()
    format_version: Mapped[int] = mapped_column(Integer)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    """The graph's ``metadata`` without ``files`` (stored in ``graph_files``)."""
    sha256: Mapped[str] = mapped_column(String(64))
    """SHA-256 of the uncompressed canonical JSON."""
    size: Mapped[int] = mapped_column(Integer)
    """Size of the uncompressed canonical JSON, in bytes."""
    data: Mapped[bytes] = mapped_column(LargeBinary)


class GraphFile(Base):
    """A file analyzed by a scan."""

    __tablename__ = "graph_files"

    scan_id: Mapped[str] = _scan_fk()
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    parser: Mapped[str] = mapped_column(String(64))
    dialect: Mapped[str | None] = mapped_column(String(32))
    encoding: Mapped[str] = mapped_column(String(64))
    statements: Mapped[int] = mapped_column(Integer)


class GraphDataset(Base):
    """A dataset of a scan's graph."""

    __tablename__ = "graph_datasets"

    scan_id: Mapped[str] = _scan_fk()
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    system: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(32))
    defined_by: Mapped[list[str]] = mapped_column(JSON)


class GraphColumn(Base):
    """A column of a dataset of a scan's graph."""

    __tablename__ = "graph_columns"

    scan_id: Mapped[str] = _scan_fk()
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    data_type: Mapped[str | None] = mapped_column(Text)
    ordinal: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index(None, "scan_id", "dataset_id"),)


class GraphTransformation(Base):
    """A statement of a scan's graph."""

    __tablename__ = "graph_transformations"

    scan_id: Mapped[str] = _scan_fk()
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parser: Mapped[str] = mapped_column(String(64))
    statement_kind: Mapped[str] = mapped_column(String(64))
    targets: Mapped[list[str]] = mapped_column(JSON)
    sources: Mapped[list[str]] = mapped_column(JSON)
    file: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    statement_index: Mapped[int | None] = mapped_column(Integer)
    sql: Mapped[str] = mapped_column(Text)


class GraphEdge(Base):
    """An edge of a scan's graph."""

    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(32))
    expression: Mapped[str | None] = mapped_column(Text)
    transformation_id: Mapped[str] = mapped_column(String(64))

    __table_args__ = (Index(None, "scan_id", "source"), Index(None, "scan_id", "target"))


class GraphCoverage(Base):
    """A coverage entry of a scan's graph."""

    __tablename__ = "graph_coverage"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    file: Mapped[str | None] = mapped_column(Text)
    start_line: Mapped[int | None] = mapped_column(Integer)
    end_line: Mapped[int | None] = mapped_column(Integer)
    statement_index: Mapped[int | None] = mapped_column(Integer)
    transformation_id: Mapped[str | None] = mapped_column(String(64))
    parser: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (Index(None, "scan_id", "code"),)
