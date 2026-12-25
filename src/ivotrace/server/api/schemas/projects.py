"""Bodies of the projects API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from ivotrace.parsers.sql.dialects import UnknownDialectError, canonical_dialect
from ivotrace.server.api.schemas.common import ApiModel, Page
from ivotrace.server.db.models import NAME_LENGTH

ProjectName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_LENGTH)
]
Description = Annotated[str, StringConstraints(max_length=10_000)]
DIALECT_HELP = "SQL dialect used when a source does not set one, e.g. 'oracle' or 'tsql'."


def _dialect(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return canonical_dialect(value)
    except UnknownDialectError as exc:
        raise ValueError(str(exc)) from None


class ProjectCreate(ApiModel):
    """A new project."""

    name: ProjectName = Field(description="Unique name of the project.")
    description: Description = ""
    default_dialect: str | None = Field(default=None, description=DIALECT_HELP)

    _check_dialect = field_validator("default_dialect")(_dialect)


class ProjectUpdate(ApiModel):
    """Fields to change; omitted fields are kept."""

    name: ProjectName | None = None
    description: Description | None = None
    default_dialect: str | None = Field(default=None, description=DIALECT_HELP)

    _check_dialect = field_validator("default_dialect")(_dialect)

    @field_validator("name", "description")
    @classmethod
    def _not_null(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("cannot be null")
        return value


class ProjectOut(BaseModel):
    """A project."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    default_dialect: str | None
    created_at: datetime
    updated_at: datetime


class ProjectPage(Page[ProjectOut]):
    """One page of projects."""
