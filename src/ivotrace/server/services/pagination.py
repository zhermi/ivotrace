"""Keyset pagination with opaque cursors.

A cursor encodes the sort key of the last item of a page. The next page
starts strictly after it, so items created meanwhile never shift a page and
no item is returned twice.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol, TypeVar

from sqlalchemy import Select, and_, or_
from sqlalchemy.orm import InstrumentedAttribute, Session

from ivotrace.server.services.errors import InvalidRequestError


class InvalidCursorError(InvalidRequestError):
    """The cursor was not produced by this API."""

    code = "INVALID_CURSOR"

    def __init__(self) -> None:
        super().__init__("invalid cursor; use the next_cursor of a previous page")


class _Keyed(Protocol):
    id: str
    created_at: datetime


ItemT = TypeVar("ItemT", bound=_Keyed)


def encode_cursor(item: _Keyed) -> str:
    """Cursor that points just after ``item``."""
    raw = json.dumps([item.created_at.isoformat(), item.id]).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """Sort key encoded in ``cursor``; raise :class:`InvalidCursorError` otherwise."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        created_at, item_id = json.loads(raw)
        moment = datetime.fromisoformat(created_at)
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError):
        raise InvalidCursorError() from None
    if not isinstance(item_id, str) or moment.tzinfo is None:
        raise InvalidCursorError()
    return moment, item_id


def paginate(
    session: Session,
    query: Select[tuple[ItemT]],
    created_at: InstrumentedAttribute[datetime],
    item_id: InstrumentedAttribute[str],
    *,
    limit: int,
    cursor: str | None,
) -> tuple[Sequence[ItemT], str | None]:
    """One page of ``query`` ordered by creation time, and the cursor of the next page."""
    if cursor is not None:
        after_time, after_id = decode_cursor(cursor)
        query = query.where(
            or_(created_at > after_time, and_(created_at == after_time, item_id > after_id))
        )
    rows: list[Any] = list(session.scalars(query.order_by(created_at, item_id).limit(limit + 1)))
    if len(rows) > limit:
        return rows[:limit], encode_cursor(rows[limit - 1])
    return rows, None
