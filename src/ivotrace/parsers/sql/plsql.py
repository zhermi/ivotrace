"""Static SQL statements inside Oracle anonymous PL/SQL blocks.

An anonymous block (``BEGIN ... END;`` or ``DECLARE ... BEGIN ... END;``) often
holds plain ``INSERT``, ``UPDATE``, ``DELETE`` or ``MERGE`` statements whose
lineage is as static as anywhere else. This module finds them, with their exact
position, so that the SQL parser can analyze them like top-level statements.

PL/SQL variables are the trap: in ``UPDATE t SET status = v_status`` the name
``v_status`` looks like a column. A statement that mentions a declared variable
or a ``FOR`` loop index, and any ``SELECT ... INTO`` (which feeds variables), is
therefore not analyzed but reported, so that no lineage is guessed. Blocks with
nested subprograms or nested ``DECLARE`` sections are left whole.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlglot.tokenizer_core import Token, TokenType

from ivotrace.parsers.sql.splitter import RawStatement, tokenize

_DML_WORDS = {"INSERT", "UPDATE", "DELETE", "MERGE"}
_QUERY_WORDS = {"SELECT", "WITH"}
_SUBPROGRAM_WORDS = {"PROCEDURE", "FUNCTION"}
_NAMED_DECLARATIONS = {"CURSOR", "TYPE", "SUBTYPE"}


@dataclass(frozen=True)
class VariableUse:
    """A statement of the block that reads or writes PL/SQL variables."""

    line: int
    names: tuple[str, ...]
    """Variables mentioned, in order of first use; empty for ``SELECT ... INTO``."""
    kind: str
    """``dml`` or ``query`` (``SELECT ... INTO``, cursor queries)."""


@dataclass
class BlockContents:
    """What can be analyzed statically inside an anonymous block."""

    statements: list[RawStatement] = field(default_factory=list)
    variable_uses: list[VariableUse] = field(default_factory=list)


def _word(token: Token) -> str:
    return token.text.upper()


def _split(tokens: list[Token]) -> list[list[Token]]:
    """Split on semicolons outside parentheses."""
    chunks: list[list[Token]] = []
    current: list[Token] = []
    depth = 0
    for token in tokens:
        if token.token_type is TokenType.L_PAREN:
            depth += 1
        elif token.token_type is TokenType.R_PAREN:
            depth = max(0, depth - 1)
        if token.token_type is TokenType.SEMICOLON and depth == 0:
            if current:
                chunks.append(current)
            current = []
            continue
        current.append(token)
    if current:
        chunks.append(current)
    return chunks


def _declared_names(declarations: list[Token]) -> set[str] | None:
    """Names declared in a ``DECLARE`` section; ``None`` if it holds subprograms."""
    if any(_word(t) in _SUBPROGRAM_WORDS for t in declarations):
        return None
    names: set[str] = set()
    for chunk in _split(declarations):
        first = _word(chunk[0])
        if first == "PRAGMA":
            continue
        if first in _NAMED_DECLARATIONS and len(chunk) > 1:
            names.add(_word(chunk[1]))
        else:
            names.add(first)
    return names


def _loop_indexes(tokens: list[Token]) -> set[str]:
    """Indexes of ``FOR x IN ...`` loops."""
    return {
        _word(tokens[i + 1])
        for i in range(len(tokens) - 2)
        if _word(tokens[i]) == "FOR" and _word(tokens[i + 2]) == "IN"
    }


def _cursor_queries(chunk: list[Token]) -> list[Token]:
    """First token of each ``FOR x IN (SELECT ...)`` cursor query of ``chunk``."""
    return [
        chunk[i + 4]
        for i in range(len(chunk) - 4)
        if _word(chunk[i]) == "FOR"
        and _word(chunk[i + 2]) == "IN"
        and chunk[i + 3].token_type is TokenType.L_PAREN
        and _word(chunk[i + 4]) in _QUERY_WORDS
    ]


def _statement_start(chunk: list[Token]) -> int | None:
    """Index of the first SQL keyword outside parentheses that starts a statement."""
    depth = 0
    for i, token in enumerate(chunk):
        if token.token_type is TokenType.L_PAREN:
            depth += 1
        elif token.token_type is TokenType.R_PAREN:
            depth = max(0, depth - 1)
        elif depth == 0 and _word(token) in _DML_WORDS | _QUERY_WORDS:
            # ``pkg.update(...)`` is a procedure call, not a statement.
            after_dot = i > 0 and chunk[i - 1].token_type is TokenType.DOT
            if not after_dot:
                return i
    return None


def _variables_used(statement: list[Token], variables: set[str]) -> tuple[str, ...]:
    """Variables named in ``statement``, as a bare name or as a record qualifier."""
    used: list[str] = []
    for i, token in enumerate(statement):
        after_dot = i > 0 and statement[i - 1].token_type is TokenType.DOT
        name = _word(token)
        if not after_dot and name in variables and name not in used:
            used.append(name)
    return tuple(used)


def extract_block_statements(block: RawStatement, dialect: str) -> BlockContents | None:
    """Static SQL statements of an Oracle anonymous block.

    Returns ``None`` when ``block`` is not an anonymous block that can be
    examined safely (routines, other dialects, nested subprograms or nested
    ``DECLARE`` sections, untokenizable text): the caller then reports the
    whole block as procedural code.
    """
    if dialect != "oracle":
        return None
    tokens = tokenize(block.text, dialect)
    if not tokens or _word(tokens[0]) not in {"DECLARE", "BEGIN"}:
        return None
    body_start = next(
        (i for i, t in enumerate(tokens) if t.token_type is TokenType.BEGIN or _word(t) == "BEGIN"),
        None,
    )
    if body_start is None:
        return None
    declared = _declared_names(tokens[1:body_start]) if body_start > 0 else set()
    body = tokens[body_start:]
    if declared is None or any(_word(t) == "DECLARE" for t in body):
        return None
    variables = declared | _loop_indexes(body)

    def line_of(token: Token) -> int:
        return block.start_line + block.text.count("\n", 0, token.start)

    contents = BlockContents()
    for declaration in _split(tokens[1:body_start]):
        if _word(declaration[0]) == "CURSOR":
            contents.variable_uses.append(VariableUse(line_of(declaration[0]), (), "query"))
    for chunk in _split(body):
        for query in _cursor_queries(chunk):
            contents.variable_uses.append(VariableUse(line_of(query), (), "query"))
        start = _statement_start(chunk)
        if start is None:
            continue
        statement = chunk[start:]
        first, last = statement[0], statement[-1]
        line = line_of(first)
        if _word(first) in _QUERY_WORDS:
            contents.variable_uses.append(VariableUse(line, (), "query"))
            continue
        used = _variables_used(statement, variables)
        if used:
            contents.variable_uses.append(VariableUse(line, used, "dml"))
            continue
        end = last.end + 1
        contents.statements.append(
            RawStatement(
                text=block.text[first.start : end],
                start=block.start + first.start,
                start_line=line,
                end_line=block.start_line + block.text.count("\n", 0, end - 1),
            )
        )
    return contents
