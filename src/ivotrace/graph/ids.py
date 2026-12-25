"""Deterministic identifiers for graph elements."""

from __future__ import annotations

import hashlib
import re

from ivotrace.graph.model import WILDCARD_COLUMN

_WHITESPACE = re.compile(r"\s+")


def sha256_hex(data: bytes) -> str:
    """Return the hexadecimal SHA-256 digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def column_id(dataset_id: str, column: str) -> str:
    """Return the id of ``column`` in ``dataset_id``."""
    return f"{dataset_id}#{column}"


def wildcard_id(dataset_id: str) -> str:
    """Return the id of the placeholder column for unknown columns of ``dataset_id``."""
    return column_id(dataset_id, WILDCARD_COLUMN)


def collapse_whitespace(text: str) -> str:
    """Collapse runs of whitespace so formatting changes do not change ids."""
    return _WHITESPACE.sub(" ", text).strip()


def transformation_id(file: str, statement_text: str, occurrence: int = 0) -> str:
    """Return a stable transformation id.

    The id depends on the file path and on the statement text (whitespace
    insensitive), not on its position: moving a statement within its file keeps
    its id. ``occurrence`` distinguishes identical statements in the same file.
    """
    payload = f"{file}\n{collapse_whitespace(statement_text)}\n{occurrence}"
    return "tx_" + sha256_hex(payload.encode("utf-8"))[:16]
