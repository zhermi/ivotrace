"""Scopes, relations and column references used during SQL name resolution.

A *scope* is one ``SELECT`` (or the target of an ``UPDATE``/``MERGE``): the
relations of its ``FROM`` clause, the aliases of its projections and the scope
that encloses it (for correlated subqueries).

A *relation* is anything a column can be read from: a dataset (table, view,
CTE), a derived table (subquery in ``FROM``, whose lineage is flattened) or a
table function (``UNNEST``...).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from sqlglot import exp

from ivotrace.graph.ids import wildcard_id
from ivotrace.graph.model import EdgeKind

_VALUE_RANK = {EdgeKind.DIRECT: 0, EdgeKind.TRANSFORM: 1, EdgeKind.AGGREGATE: 2}


def compose(outer: EdgeKind, inner: EdgeKind) -> EdgeKind:
    """Kind of a derivation chained through another one (the strongest wins)."""
    if EdgeKind.UNKNOWN in (outer, inner):
        return EdgeKind.UNKNOWN
    if outer.is_control:
        return outer
    if inner.is_control:
        return inner
    return outer if _VALUE_RANK[outer] >= _VALUE_RANK[inner] else inner


@dataclass(frozen=True)
class Ref:
    """A source column contributing to a value."""

    column_id: str
    dataset_id: str
    kind: EdgeKind
    expression: str | None = None

    def with_kind(self, kind: EdgeKind) -> Ref:
        return Ref(self.column_id, self.dataset_id, kind, self.expression)

    def with_expression(self, expression: str | None) -> Ref:
        return Ref(self.column_id, self.dataset_id, self.kind, expression)


def unknown_ref(dataset_id: str, expression: str | None = None) -> Ref:
    """A reference to "some unknown columns" of a dataset."""
    return Ref(wildcard_id(dataset_id), dataset_id, EdgeKind.UNKNOWN, expression)


@dataclass
class OutputColumn:
    """One column produced by a query."""

    name: str
    refs: list[Ref] = field(default_factory=list)
    expression: exp.Expression | None = None
    """Expression computing it, with derived-table columns substituted; ``None`` if not unique."""
    wildcard: bool = False
    """``True`` for the placeholder of columns hidden behind an unresolved ``*``."""


@dataclass
class QueryLineage:
    """Lineage of a query: its output columns and the columns controlling its rows."""

    columns: list[OutputColumn] = field(default_factory=list)
    controls: list[Ref] = field(default_factory=list)
    """References with kind ``filter``/``join`` (or ``unknown``) that decide which rows exist."""

    @property
    def open(self) -> bool:
        """``True`` when some output columns are unknown (unresolved ``*``)."""
        return any(c.wildcard for c in self.columns)

    def named_columns(self) -> list[OutputColumn]:
        return [c for c in self.columns if not c.wildcard]

    def column(self, name: str) -> OutputColumn | None:
        for col in self.columns:
            if not col.wildcard and col.name == name:
                return col
        return None

    def wildcard_refs(self) -> list[Ref]:
        refs: list[Ref] = []
        for col in self.columns:
            if col.wildcard:
                refs.extend(col.refs)
        return refs


class RelationKind(Enum):
    DATASET = "dataset"
    DERIVED = "derived"
    FUNCTION = "function"


@dataclass
class Relation:
    """A source of columns in a scope."""

    alias: str
    kind: RelationKind
    dataset_id: str | None = None
    qualified: tuple[str, ...] = ()
    """Normalized name parts of a dataset relation, to match ``schema.table.column``."""
    columns: list[str] | None = None
    """Known column names, in order; ``None`` when unknown."""
    open: bool = True
    """``True`` when the relation may have columns besides :attr:`columns`."""
    derived: QueryLineage | None = None
    function_refs: list[Ref] = field(default_factory=list)
    """For table functions: the columns their arguments read."""
    extra_aliases: tuple[str, ...] = ()
    """Other names that designate this relation (e.g. BigQuery ``UNNEST(x) AS item``)."""

    def has_column(self, name: str) -> bool | None:
        """``True``/``False`` when known for sure, ``None`` when it cannot be told."""
        if self.columns is not None and name in self.columns:
            return True
        return None if self.open else False

    def matches(self, qualifier: tuple[str, ...]) -> bool:
        if len(qualifier) == 1 and (
            qualifier[0] == self.alias or qualifier[0] in self.extra_aliases
        ):
            return True
        return bool(self.qualified) and self.qualified[-len(qualifier) :] == qualifier


@dataclass
class Scope:
    """Name resolution scope of one query block."""

    relations: list[Relation] = field(default_factory=list)
    parent: Scope | None = None
    projection_aliases: dict[str, OutputColumn] = field(default_factory=dict)

    def chain(self) -> list[Scope]:
        scopes: list[Scope] = []
        current: Scope | None = self
        while current is not None:
            scopes.append(current)
            current = current.parent
        return scopes
