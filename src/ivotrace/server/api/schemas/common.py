"""Bodies shared by several domains."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from ivotrace.parsers.sql.dialects import UnknownDialectError, canonical_dialect

DEFAULT_LIMIT = 50
MAX_LIMIT = 500

ItemT = TypeVar("ItemT")


class ApiModel(BaseModel):
    """Base of request bodies: unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[ItemT]):
    """One page of a list; pass ``next_cursor`` as ``cursor`` to get the next one."""

    items: list[ItemT]
    next_cursor: str | None = Field(
        description="Cursor of the next page, or null on the last page."
    )


def check_dialect(value: str | None) -> str | None:
    """Validator: the canonical name of a SQL dialect, or ``None``."""
    if value is None:
        return None
    try:
        return canonical_dialect(value)
    except UnknownDialectError as exc:
        raise ValueError(str(exc)) from None
