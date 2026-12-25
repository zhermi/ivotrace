"""Pydantic models of the IvoTrace provenance graph (format version 1).

The graph is the contract between parsers, analyses and exports. It is
documented in ``docs/GRAPH_FORMAT.md``; any change to these models must bump
``FORMAT_VERSION`` or stay backward compatible.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FORMAT_VERSION: Literal[1] = 1

WILDCARD_COLUMN = "*"
"""Name of the placeholder column that stands for "columns not known statically"."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False, use_enum_values=False)


class DatasetKind(StrEnum):
    """What a dataset is."""

    TABLE = "table"
    VIEW = "view"
    FILE = "file"
    TEMP = "temp"
    CTE = "cte"
    QUERY = "query"
    EXTERNAL = "external"


class DatasetOrigin(StrEnum):
    """How IvoTrace learned about a dataset, from strongest to weakest evidence."""

    DEFINED = "defined"
    """Created by a statement of the analyzed code (CREATE TABLE/VIEW, CTE, SELECT INTO...)."""
    CATALOG = "catalog"
    """Described by the schema catalog supplied by the user."""
    REFERENCED = "referenced"
    """Only read or written by the analyzed code; its definition is elsewhere."""


class EdgeKind(StrEnum):
    """How a source column contributes to a target."""

    DIRECT = "direct"
    TRANSFORM = "transform"
    AGGREGATE = "aggregate"
    FILTER = "filter"
    JOIN = "join"
    UNKNOWN = "unknown"

    @property
    def is_control(self) -> bool:
        """``True`` for control lineage (decides which rows exist or match)."""
        return self in (EdgeKind.FILTER, EdgeKind.JOIN)


class TargetType(StrEnum):
    """Whether an edge points to a column or to a whole dataset."""

    COLUMN = "column"
    DATASET = "dataset"


class Severity(StrEnum):
    """Severity of a coverage entry."""

    INFO = "info"
    """Nothing was lost: the element carries no lineage (GRANT, DROP...) or was handled fully."""
    WARNING = "warning"
    """Lineage is partial: some derivations are ``unknown`` or approximated."""
    ERROR = "error"
    """The element could not be analyzed at all (syntax error, unreadable file)."""


class SourceLocation(_Model):
    """A span of source code. Lines are 1-based and inclusive."""

    file: str = Field(description="Path relative to the scan root, with '/' separators.")
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    statement_index: int | None = Field(
        default=None, ge=0, description="0-based index of the statement in the file."
    )


class Column(_Model):
    """A column of a dataset."""

    id: str = Field(description="'<dataset_id>#<column name>'.")
    name: str
    data_type: str | None = None
    ordinal: int | None = Field(
        default=None, ge=0, description="0-based position when the column order is known."
    )


class Dataset(_Model):
    """A table, view, file, temporary table, CTE or query result."""

    id: str = Field(description="Stable identifier, e.g. 'oracle://SALES.ORDERS'.")
    name: str = Field(description="Human-readable qualified name.")
    kind: DatasetKind
    system: str = Field(description="System or dialect namespace, e.g. 'oracle'.")
    origin: DatasetOrigin
    columns: list[Column] = Field(default_factory=list)
    defined_by: list[str] = Field(
        default_factory=list, description="Ids of the transformations that create this dataset."
    )


class Transformation(_Model):
    """One statement that reads and/or produces datasets."""

    id: str
    parser: str = Field(description="Name of the parser plugin that produced it.")
    statement_kind: str = Field(description="e.g. 'select', 'insert_select', 'create_view'.")
    targets: list[str] = Field(default_factory=list, description="Ids of the datasets written.")
    sources: list[str] = Field(default_factory=list, description="Ids of the datasets read.")
    source_location: SourceLocation
    sql: str = Field(description="Normalized text of the statement.")


class Edge(_Model):
    """A provenance edge from a source column to a target column or dataset."""

    source: str = Field(description="Id of the source column.")
    target: str = Field(description="Id of the target column, or of the dataset (control edges).")
    target_type: TargetType = TargetType.COLUMN
    kind: EdgeKind
    expression: str | None = Field(
        default=None, description="SQL of the derivation or of the controlling condition."
    )
    transformation_id: str


class CoverageEntry(_Model):
    """Something that could not be analyzed, or only partially."""

    code: str = Field(description="Stable machine-readable reason, e.g. 'SELECT_STAR_UNRESOLVED'.")
    severity: Severity
    message: str
    location: SourceLocation | None = None
    transformation_id: str | None = None
    parser: str | None = None


class FileInfo(_Model):
    """A file that was analyzed."""

    path: str = Field(description="Path relative to the scan root, with '/' separators.")
    sha256: str
    size: int = Field(ge=0, description="Size in bytes.")
    parser: str
    dialect: str | None = None
    encoding: str
    statements: int = Field(default=0, ge=0, description="Number of statements found.")


class Metadata(_Model):
    """Provenance of the graph itself."""

    generator: str = "ivotrace"
    ivotrace_version: str
    generated_at: str | None = Field(
        default=None,
        description="ISO 8601 UTC timestamp; null unless requested, to keep output reproducible.",
    )
    source_commit: str | None = Field(
        default=None, description="Git commit of the analyzed sources, when available."
    )
    source_dirty: bool | None = Field(
        default=None, description="True when the Git working tree had uncommitted changes."
    )
    dialect: str | None = None
    catalog_sha256: str | None = Field(
        default=None, description="SHA-256 of the schema catalog file used, if any."
    )
    files: list[FileInfo] = Field(default_factory=list)


class ProvenanceGraph(_Model):
    """The complete provenance graph, as serialized in ``lineage.json``."""

    format_version: Literal[1] = FORMAT_VERSION
    metadata: Metadata
    datasets: list[Dataset] = Field(default_factory=list)
    transformations: list[Transformation] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    coverage: list[CoverageEntry] = Field(default_factory=list)
