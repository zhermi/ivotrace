"""SQL dialects supported by the SQL parser, and their naming rules."""

from __future__ import annotations

from dataclasses import dataclass

from sqlglot import exp
from sqlglot.dialects.dialect import Dialect, NormalizationStrategy

SUPPORTED_DIALECTS: tuple[str, ...] = (
    "ansi",
    "bigquery",
    "duckdb",
    "oracle",
    "postgres",
    "snowflake",
    "tsql",
)
"""Dialects covered by the corpus. Other sqlglot dialects are accepted on a best-effort basis."""

DEFAULT_DIALECT = "ansi"

_ALIASES = {"postgresql": "postgres", "mssql": "tsql", "sqlserver": "tsql", "sql": "ansi"}

# Unqualified names that look like columns but are pseudo-columns or keywords:
# they carry no lineage.
_PSEUDO_COLUMNS: dict[str, frozenset[str]] = {
    "oracle": frozenset(
        {"ROWNUM", "ROWID", "LEVEL", "SYSDATE", "SYSTIMESTAMP", "USER", "UID", "CONNECT_BY_ISLEAF"}
    ),
    "tsql": frozenset({"GETDATE", "CURRENT_USER", "SYSTEM_USER"}),
    "postgres": frozenset({"CURRENT_USER", "SESSION_USER", "CURRENT_SCHEMA"}),
    "snowflake": frozenset({"CURRENT_USER", "CURRENT_ROLE"}),
}
_COMMON_PSEUDO_COLUMNS = frozenset(
    {"CURRENT_DATE", "CURRENT_TIME", "CURRENT_TIMESTAMP", "LOCALTIME", "LOCALTIMESTAMP"}
)


class UnknownDialectError(ValueError):
    """Raised for a dialect sqlglot does not know."""


def canonical_dialect(name: str | None) -> str:
    """Return the IvoTrace name of a dialect (``None`` means ANSI)."""
    if not name:
        return DEFAULT_DIALECT
    lowered = name.strip().lower()
    lowered = _ALIASES.get(lowered, lowered)
    if lowered == DEFAULT_DIALECT:
        return lowered
    try:
        Dialect.get_or_raise(lowered)
    except ValueError as exc:
        raise UnknownDialectError(
            f"unknown SQL dialect {name!r}; supported: {', '.join(SUPPORTED_DIALECTS)}"
        ) from exc
    return lowered


def sqlglot_dialect(dialect: str) -> str:
    """Return the sqlglot name of an IvoTrace dialect."""
    return "" if dialect == DEFAULT_DIALECT else dialect


@dataclass(frozen=True)
class Naming:
    """Identifier normalization and dataset ids for one dialect and namespace."""

    dialect: str
    namespace: str
    default_schema: str | None = None

    @property
    def _dialect(self) -> Dialect:
        return Dialect.get_or_raise(sqlglot_dialect(self.dialect))

    def normalize(self, name: str, *, quoted: bool = False, table_part: bool = False) -> str:
        """Normalize an identifier the way the database resolves it.

        Quoted identifiers keep their case, except in case-insensitive dialects
        (T-SQL, DuckDB) where ``[Orders]`` and ``orders`` are the same object.
        """
        strategy = self._dialect.normalization_strategy
        if strategy is NormalizationStrategy.CASE_INSENSITIVE:
            return name.lower()
        if strategy is NormalizationStrategy.CASE_INSENSITIVE_EXCEPT_TABLES:
            return name if table_part else name.lower()
        if quoted:
            return name
        if strategy is NormalizationStrategy.UPPERCASE:
            return name.upper()
        if strategy is NormalizationStrategy.CASE_SENSITIVE:
            return name
        if strategy is NormalizationStrategy.CASE_INSENSITIVE_EXCEPT_TABLES and table_part:
            return name
        return name.lower()

    def identifier(self, node: exp.Expression | None, *, table_part: bool = False) -> str | None:
        """Normalize an identifier node (``None`` stays ``None``)."""
        if node is None:
            return None
        if isinstance(node, exp.Identifier):
            return self.normalize(node.this, quoted=bool(node.quoted), table_part=table_part)
        return self.normalize(node.name, table_part=table_part)

    def is_pseudo_column(self, name: str) -> bool:
        upper = name.upper()
        return upper in _COMMON_PSEUDO_COLUMNS or upper in _PSEUDO_COLUMNS.get(
            self.dialect, frozenset()
        )

    def table_parts(self, table: exp.Table) -> tuple[str, ...]:
        """Return the normalized ``(catalog, schema, name)`` parts present on ``table``."""
        parts = []
        for key in ("catalog", "db"):
            value = self.identifier(table.args.get(key), table_part=True)
            if value:
                parts.append(value)
        name = self.identifier(table.this, table_part=True) if table.this else None
        parts.append(name or "")
        return tuple(parts)

    def qualify(self, parts: tuple[str, ...]) -> tuple[str, ...]:
        """Prepend the default schema to unqualified names."""
        if len(parts) == 1 and self.default_schema:
            return (self.normalize(self.default_schema, table_part=True), *parts)
        return parts

    def dataset_id(self, parts: tuple[str, ...]) -> str:
        return f"{self.namespace}://{'.'.join(self.qualify(parts))}"

    def dataset_name(self, parts: tuple[str, ...]) -> str:
        return ".".join(self.qualify(parts))

    def temp_dataset_id(self, file: str, name: str) -> str:
        """Id of a session-local temporary table: scoped to its file."""
        return f"{self.namespace}://temp/{file}/{name}"

    def dataset_id_from_text(self, qualified: str) -> str:
        """Dataset id of a qualified name as written in SQL (used for catalog keys)."""
        try:
            table = exp.to_table(qualified, dialect=sqlglot_dialect(self.dialect))
        except Exception:
            table = None
        if table is None or not table.name:
            return self.dataset_id((self.normalize(qualified, table_part=True),))
        return self.dataset_id(self.table_parts(table))
