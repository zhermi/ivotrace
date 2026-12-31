"""Bodies of the sources API."""

from __future__ import annotations

import codecs
import re
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from ivotrace.server.api.schemas.common import ApiModel, Page, check_dialect
from ivotrace.server.db.models import NAME_LENGTH, SourceKind

SourceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_LENGTH)
]
Pattern = Annotated[str, StringConstraints(min_length=1, max_length=500)]
MAX_PATTERNS = 100
_DRIVE = re.compile(r"^[A-Za-z]:")


class UploadSourceConfig(ApiModel):
    """How the files of an uploaded archive are scanned; mirrors ``ivotrace scan`` options."""

    dialect: str | None = Field(
        default=None,
        description="SQL dialect, e.g. 'oracle'; the project's default dialect when not set.",
    )
    include: list[Pattern] = Field(
        default_factory=list,
        max_length=MAX_PATTERNS,
        description="Glob patterns of the files to scan, relative to the archive root.",
    )
    exclude: list[Pattern] = Field(
        default_factory=list,
        max_length=MAX_PATTERNS,
        description="Glob patterns of the files to skip.",
    )
    encoding: str | None = Field(
        default=None,
        max_length=64,
        description="Encoding of the files; UTF-8, then cp1252, when not set.",
    )
    namespace: str | None = Field(
        default=None,
        min_length=1,
        max_length=NAME_LENGTH,
        description="System part of dataset ids; the dialect when not set.",
    )
    schema_file: str | None = Field(
        default=None,
        min_length=1,
        max_length=1000,
        description="Schema catalog (YAML or JSON) inside the archive, e.g. 'catalog/schema.yml'.",
    )

    _check_dialect = field_validator("dialect")(check_dialect)

    @field_validator("encoding")
    @classmethod
    def _known_encoding(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return codecs.lookup(value).name
        except LookupError:
            raise ValueError(f"unknown encoding {value!r}") from None

    @field_validator("schema_file")
    @classmethod
    def _relative_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = value.split("/")
        if (
            "\\" in value
            or value.startswith("/")
            or _DRIVE.match(value)
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("must be a relative path inside the archive, with '/' separators")
        return value


class SourceCreate(ApiModel):
    """A new source."""

    name: SourceName = Field(description="Name of the source, unique in its project.")
    kind: SourceKind = Field(
        default=SourceKind.UPLOAD,
        description="Where the code comes from; only 'upload' is supported for now.",
    )
    config: UploadSourceConfig = Field(default_factory=UploadSourceConfig)


class SourceUpdate(ApiModel):
    """Fields to change; omitted fields are kept. ``config`` replaces the whole configuration."""

    name: SourceName | None = None
    config: UploadSourceConfig | None = None

    @field_validator("name", "config")
    @classmethod
    def _not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("cannot be null")
        return value


class SourceOut(BaseModel):
    """A source."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    name: str
    kind: SourceKind
    config: UploadSourceConfig
    created_at: datetime
    updated_at: datetime


class SourcePage(Page[SourceOut]):
    """One page of sources."""


class ArchiveOut(BaseModel):
    """An archive uploaded to a source."""

    model_config = ConfigDict(from_attributes=True)

    sha256: str = Field(description="SHA-256 of the archive; it identifies the archive.")
    size: int = Field(description="Size of the archive, in bytes.")
    extracted_size: int = Field(description="Total size of its files, in bytes.")
    file_count: int = Field(description="Number of files in the archive.")
    created_at: datetime = Field(description="First upload of this archive.")
    uploaded_at: datetime = Field(description="Last upload of this archive.")


class ArchivePage(Page[ArchiveOut]):
    """One page of archives."""
