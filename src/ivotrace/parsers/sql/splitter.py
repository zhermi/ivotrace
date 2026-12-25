"""Split a SQL script into statements, keeping their exact position.

Splitting happens in three layers:

1. **Batches.** Client-side separator lines end a batch: ``GO`` for T-SQL,
   ``/`` for Oracle SQL*Plus.
2. **Statements.** Inside a batch, top-level semicolons end a statement. The
   sqlglot tokenizer is used, so semicolons inside strings, quoted identifiers
   and comments are ignored.
3. **Procedural blocks.** PL/SQL and T-SQL procedural code (``DECLARE ... BEGIN
   ... END``, ``CREATE PROCEDURE``...) is kept as a single statement flagged as
   procedural; its analysis is reported in the coverage instead of being guessed.
"""

from __future__ import annotations

import bisect
import itertools
import re
from dataclasses import dataclass

from sqlglot.errors import TokenError
from sqlglot.tokenizer_core import Token, TokenType

from ivotrace.parsers.sql.dialects import sqlglot_dialect

_GO_LINE = re.compile(r"^[ \t]*GO(?:[ \t]+\d+)?[ \t]*;?[ \t]*$", re.IGNORECASE)
_SLASH_LINE = re.compile(r"^[ \t]*/[ \t]*$")

_ROUTINE_WORDS = {"PROCEDURE", "FUNCTION", "PACKAGE", "TRIGGER", "TYPE", "PROC"}
_CREATE_MODIFIERS = {"OR", "REPLACE", "ALTER", "EDITIONABLE", "NONEDITIONABLE"}


@dataclass(frozen=True)
class RawStatement:
    """A statement as it appears in the file."""

    text: str
    start: int
    """Offset of the first character in the file text."""
    start_line: int
    end_line: int
    procedural: bool = False
    """``True`` for PL/SQL or T-SQL procedural blocks."""


class _Lines:
    def __init__(self, text: str) -> None:
        self._starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self._starts, offset)


def _batches(text: str, dialect: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` offsets of client-side batches."""
    pattern = {"tsql": _GO_LINE, "oracle": _SLASH_LINE}.get(dialect)
    if pattern is None:
        return [(0, len(text))]
    batches: list[tuple[int, int]] = []
    start = 0
    offset = 0
    for line in text.splitlines(keepends=True):
        if pattern.match(line.rstrip("\r\n")):
            batches.append((start, offset))
            start = offset + len(line)
        offset += len(line)
    batches.append((start, len(text)))
    return batches


def tokenize(text: str, dialect: str) -> list[Token] | None:
    """Tokens of ``text`` with the sqlglot tokenizer of ``dialect``, or ``None`` if it fails."""
    from sqlglot.dialects.dialect import Dialect

    try:
        return list(Dialect.get_or_raise(sqlglot_dialect(dialect)).tokenize(text))
    except TokenError:
        return None


def _word(token: Token) -> str:
    return token.text.upper()


def _is_procedural_start(tokens: list[Token], dialect: str) -> bool:
    if not tokens:
        return False
    first = _word(tokens[0])
    second = _word(tokens[1]) if len(tokens) > 1 else ""
    if dialect == "oracle" and first in {"DECLARE", "BEGIN"}:
        return True
    if (
        dialect == "tsql"
        and first == "BEGIN"
        and second not in {"TRAN", "TRANSACTION", "DISTRIBUTED"}
    ):
        return True
    if first in {"CREATE", "ALTER"} and dialect in {"oracle", "tsql"}:
        for token in tokens[1:6]:
            word = _word(token)
            if word in _ROUTINE_WORDS:
                return True
            if word not in _CREATE_MODIFIERS:
                return False
    return False


def _split_batch(tokens: list[Token], dialect: str) -> list[tuple[list[Token], bool]]:
    """Split the tokens of one batch on top-level semicolons."""
    if _is_procedural_start(tokens, dialect):
        return [(tokens, True)]
    chunks: list[tuple[list[Token], bool]] = []
    current: list[Token] = []
    block_stack: list[str] = []
    procedural = False
    for i, token in enumerate(tokens):
        word = _word(token)
        if token.token_type is TokenType.SEMICOLON and not block_stack:
            if current:
                chunks.append((current, procedural))
            current, procedural = [], False
            continue
        if not current and _is_procedural_start(tokens[i:], dialect):
            return [*chunks, (tokens[i:], True)]
        if word == "CASE":
            block_stack.append("CASE")
        elif dialect == "tsql" and word == "BEGIN":
            following = _word(tokens[i + 1]) if i + 1 < len(tokens) else ""
            if following not in {"TRAN", "TRANSACTION", "DISTRIBUTED"}:
                block_stack.append("BEGIN")
                procedural = True
        elif word == "END" and block_stack:
            block_stack.pop()
        current.append(token)
    if current:
        chunks.append((current, procedural))
    return chunks


def split_statements(text: str, dialect: str) -> list[RawStatement]:
    """Split ``text`` into statements (comments-only chunks are dropped)."""
    lines = _Lines(text)
    statements: list[RawStatement] = []
    for batch_start, batch_end in _batches(text, dialect):
        batch = text[batch_start:batch_end]
        if not batch.strip():
            continue
        tokens = tokenize(batch, dialect)
        if tokens is None:
            # Untokenizable (e.g. an unterminated string): keep the batch whole so
            # that the parse error is reported with its location.
            stripped = batch.strip()
            start = batch_start + batch.index(stripped)
            statements.append(
                RawStatement(
                    stripped, start, lines.line_of(start), lines.line_of(start + len(stripped) - 1)
                )
            )
            continue
        for chunk, procedural in _split_batch(tokens, dialect):
            start = batch_start + chunk[0].start
            end = batch_start + chunk[-1].end + 1
            statements.append(
                RawStatement(
                    text=text[start:end],
                    start=start,
                    start_line=lines.line_of(start),
                    end_line=lines.line_of(end - 1),
                    procedural=procedural,
                )
            )
    return statements


# --- T-SQL statements without semicolons -------------------------------------------

_TSQL_ALWAYS_START = {
    "CREATE", "DROP", "ALTER", "TRUNCATE", "EXEC", "EXECUTE", "DECLARE", "PRINT", "USE",
    "GRANT", "REVOKE", "RETURN", "MERGE",
}  # fmt: skip
_TSQL_DML_START = {"INSERT", "UPDATE", "DELETE"}
_SET_OPERATORS = {"UNION", "ALL", "EXCEPT", "INTERSECT", "MINUS", "DISTINCT"}


def split_tsql_without_semicolons(statement: RawStatement, dialect: str) -> list[RawStatement]:
    """Split a T-SQL chunk whose statements are not separated by semicolons.

    T-SQL allows ``SELECT ... INTO #t FROM x INSERT INTO y SELECT ...`` without
    any separator. This splits on keywords that start a statement at the top
    level. It is only used when the chunk does not parse as a single statement;
    a wrong split surfaces as a parse error in the coverage, never as lineage.
    """
    tokens = tokenize(statement.text, dialect)
    if not tokens:
        return [statement]
    cut_points: list[int] = []
    depth = 0
    chunk_has_select = False
    chunk_has_update = False
    chunk_start = 0
    for i, token in enumerate(tokens):
        word = _word(token)
        prev = _word(tokens[i - 1]) if i > 0 else ""
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if token.token_type is TokenType.L_PAREN:
            depth += 1
        elif token.token_type is TokenType.R_PAREN:
            depth = max(0, depth - 1)
        if depth > 0 or i == chunk_start:
            if depth == 0:
                chunk_has_select = word == "SELECT"
                chunk_has_update = word in {"UPDATE", "MERGE"}
            continue
        starts = False
        if word in _TSQL_ALWAYS_START or (word in _TSQL_DML_START and prev not in {"THEN", "ON"}):
            starts = True
        elif word == "SELECT":
            starts = chunk_has_select and prev not in _SET_OPERATORS
        elif word == "SET":
            starts = not chunk_has_update
        elif word == "WITH":
            starts = (
                nxt is not None and nxt.token_type is not TokenType.L_PAREN and prev not in {"AS"}
            )
        if starts:
            cut_points.append(i)
            chunk_start = i
            chunk_has_select = word == "SELECT"
            chunk_has_update = word in {"UPDATE", "MERGE"}
        else:
            chunk_has_select = chunk_has_select or word == "SELECT"
            chunk_has_update = chunk_has_update or word in {"UPDATE", "MERGE"}
    if not cut_points:
        return [statement]
    bounds = [0, *cut_points, len(tokens)]
    base_lines = _Lines(statement.text)
    pieces: list[RawStatement] = []
    for lo, hi in itertools.pairwise(bounds):
        first, last = tokens[lo], tokens[hi - 1]
        start, end = first.start, last.end + 1
        pieces.append(
            RawStatement(
                text=statement.text[start:end],
                start=statement.start + start,
                start_line=statement.start_line + base_lines.line_of(start) - 1,
                end_line=statement.start_line + base_lines.line_of(end - 1) - 1,
            )
        )
    return pieces
