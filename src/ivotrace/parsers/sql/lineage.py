"""Column-level lineage of one SQL statement.

:class:`StatementAnalyzer` walks the sqlglot AST of a statement, resolves every
column reference through aliases, CTEs, derived tables and ``*``, classifies
each derivation (``direct``, ``transform``, ``aggregate``, ``filter``, ``join``)
and reports everything it cannot resolve as ``unknown`` edges plus coverage
entries. It never guesses: an ambiguous reference is reported, not picked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlglot import exp

from ivotrace.graph.ids import column_id, wildcard_id
from ivotrace.graph.model import (
    WILDCARD_COLUMN,
    Column,
    CoverageEntry,
    Dataset,
    DatasetKind,
    DatasetOrigin,
    Edge,
    EdgeKind,
    Severity,
    SourceLocation,
    TargetType,
)
from ivotrace.parsers.sql.dialects import Naming, sqlglot_dialect
from ivotrace.parsers.sql.splitter import RawStatement
from ivotrace.resolve.catalog import Catalog, ColumnSchema, TableSchema
from ivotrace.resolve.scope import (
    OutputColumn,
    QueryLineage,
    Ref,
    Relation,
    RelationKind,
    Scope,
    compose,
    unknown_ref,
)

_DUAL = {"DUAL", "SYS.DUAL"}


@dataclass
class _ColumnDraft:
    name: str
    data_type: str | None = None
    ordinal: int | None = None


@dataclass
class _DatasetDraft:
    id: str
    name: str
    kind: DatasetKind
    origin: DatasetOrigin
    columns: dict[str, _ColumnDraft] = field(default_factory=dict)
    defined_by: set[str] = field(default_factory=set)


@dataclass
class _Cte:
    name: str
    dataset_id: str
    lineage: QueryLineage


@dataclass
class StatementOutcome:
    """Everything one statement contributes to the graph."""

    statement_kind: str
    datasets: list[Dataset]
    edges: list[Edge]
    coverage: list[CoverageEntry]
    sources: list[str]
    targets: list[str]
    definitions: list[TableSchema]
    has_lineage: bool
    """``False`` for statements that carry no lineage (GRANT, DROP...)."""


class _Unsupported(Exception):
    """Internal signal: the statement cannot be analyzed further."""


def _conjuncts(node: exp.Expression) -> list[exp.Expression]:
    if isinstance(node, exp.And):
        return _conjuncts(node.this) + _conjuncts(node.expression)
    if isinstance(node, exp.Paren) and isinstance(node.this, exp.And):
        return _conjuncts(node.this)
    return [node]


def _has_outer_join_mark(node: exp.Expression) -> bool:
    """Whether ``node`` uses Oracle's ``(+)`` mark, outside nested queries."""
    if isinstance(node, (exp.Select, exp.Subquery)):
        return False
    if isinstance(node, exp.Column) and node.args.get("join_mark"):
        return True
    return any(_has_outer_join_mark(child) for child in node.iter_expressions())


# Functions whose value is computed from several rows although they are not aggregates.
_MULTI_ROW_FUNCTIONS = frozenset({"SYS_CONNECT_BY_PATH"})


def _unwrap(node: exp.Expression) -> exp.Expression:
    while isinstance(node, (exp.Alias, exp.Paren)):
        node = node.this
    return node


class StatementAnalyzer:
    """Computes the lineage of one parsed statement."""

    def __init__(
        self,
        *,
        naming: Naming,
        catalog: Catalog,
        file: str,
        statement: RawStatement,
        statement_index: int,
        transformation_id: str,
        parser_name: str,
    ) -> None:
        self.naming = naming
        self.catalog = catalog
        self.file = file
        self.statement = statement
        self.statement_index = statement_index
        self.tx = transformation_id
        self.parser_name = parser_name
        self.dialect = sqlglot_dialect(naming.dialect)
        self._datasets: dict[str, _DatasetDraft] = {}
        self._edges: list[Edge] = []
        self._coverage: list[CoverageEntry] = []
        self._sources: set[str] = set()
        self._targets: set[str] = set()
        self._definitions: list[TableSchema] = []
        self._cte_names: set[str] = set()

    # ------------------------------------------------------------------ reporting

    def _line_of(self, node: exp.Expression | None) -> int | None:
        if node is None:
            return None
        for sub in node.walk():
            line = sub.meta.get("line") if sub.meta else None
            if isinstance(line, int):
                return self.statement.start_line + line - 1
        return None

    def report(
        self, code: str, severity: Severity, message: str, node: exp.Expression | None = None
    ) -> None:
        line = self._line_of(node)
        start, end = (line, line) if line else (self.statement.start_line, self.statement.end_line)
        self._coverage.append(
            CoverageEntry(
                code=code,
                severity=severity,
                message=message,
                location=SourceLocation(
                    file=self.file,
                    start_line=start,
                    end_line=end,
                    statement_index=self.statement_index,
                ),
                transformation_id=self.tx,
                parser=self.parser_name,
            )
        )

    def sql(self, node: exp.Expression) -> str:
        try:
            return node.sql(dialect=self.dialect)
        except Exception:  # generation failures must not break the analysis
            return str(node)

    # ------------------------------------------------------------------ datasets

    def _dataset(
        self,
        dataset_id: str,
        name: str,
        kind: DatasetKind,
        origin: DatasetOrigin = DatasetOrigin.REFERENCED,
    ) -> _DatasetDraft:
        draft = self._datasets.get(dataset_id)
        if draft is None:
            draft = _DatasetDraft(dataset_id, name, kind, origin)
            self._datasets[dataset_id] = draft
        elif origin is DatasetOrigin.DEFINED and draft.origin is not DatasetOrigin.DEFINED:
            draft.origin, draft.kind = origin, kind
        return draft

    def _column(self, dataset_id: str, name: str) -> None:
        draft = self._datasets.get(dataset_id)
        if draft is None or name in draft.columns:
            return
        schema = self.catalog.get(dataset_id)
        known = schema.find(name) if schema else None
        ordinal = None
        if schema is not None and known is not None:
            ordinal = schema.column_names().index(name)
        draft.columns[name] = _ColumnDraft(name, known.data_type if known else None, ordinal)

    def _table_relation(self, table: exp.Table, ctes: dict[str, _Cte]) -> Relation:
        parts = self.naming.table_parts(table)
        alias_node = table.args.get("alias")
        alias = self.naming.identifier(alias_node.this) if alias_node and alias_node.this else None
        if len(parts) == 1 and parts[0] in ctes:
            cte = ctes[parts[0]]
            return self._cte_relation(cte, alias or parts[0], alias_node)
        identifier = table.this
        is_temp = isinstance(identifier, exp.Identifier) and bool(identifier.args.get("temporary"))
        if is_temp or (parts[-1].startswith("#")):
            name = parts[-1] if parts[-1].startswith("#") else f"#{parts[-1]}"
            dataset_id = self.naming.temp_dataset_id(self.file, name)
            self._dataset(dataset_id, name, DatasetKind.TEMP)
            qualified: tuple[str, ...] = (name,)
        else:
            dataset_id = self.naming.dataset_id(parts)
            qualified = self.naming.qualify(parts)
            kind = DatasetKind.TABLE
            origin = (
                DatasetOrigin.CATALOG
                if dataset_id in self.catalog.user_tables()
                else DatasetOrigin.REFERENCED
            )
            self._dataset(dataset_id, self.naming.dataset_name(parts), kind, origin)
        self._sources.add(dataset_id)
        schema = self.catalog.get(dataset_id)
        relation = Relation(
            alias=alias or qualified[-1],
            kind=RelationKind.DATASET,
            dataset_id=dataset_id,
            qualified=qualified,
            columns=schema.column_names() if schema else None,
            open=schema is None,
        )
        return self._apply_column_aliases(relation, alias_node)

    def _cte_relation(self, cte: _Cte, alias: str, alias_node: exp.Expression | None) -> Relation:
        relation = Relation(
            alias=alias,
            kind=RelationKind.DATASET,
            dataset_id=cte.dataset_id,
            qualified=(cte.name,),
            columns=[c.name for c in cte.lineage.named_columns()],
            open=cte.lineage.open,
        )
        return self._apply_column_aliases(relation, alias_node)

    def _apply_column_aliases(
        self, relation: Relation, alias_node: exp.Expression | None
    ) -> Relation:
        """Handle ``FROM t AS x(a, b)``: rename columns positionally through a derived relation."""
        if not isinstance(alias_node, exp.TableAlias) or not alias_node.columns:
            return relation
        names = [self.naming.identifier(c) or "" for c in alias_node.columns]
        source_names = relation.columns or []
        lineage = QueryLineage()
        for i, name in enumerate(names):
            if i < len(source_names) and relation.dataset_id:
                ref = Ref(
                    column_id(relation.dataset_id, source_names[i]),
                    relation.dataset_id,
                    EdgeKind.DIRECT,
                )
                lineage.columns.append(OutputColumn(name, [ref]))
            elif relation.kind is RelationKind.DERIVED and relation.derived:
                named = relation.derived.named_columns()
                if i < len(named):
                    lineage.columns.append(
                        OutputColumn(name, list(named[i].refs), named[i].expression)
                    )
            else:
                ds = relation.dataset_id or "?"
                lineage.columns.append(OutputColumn(name, [unknown_ref(ds)]))
                self.report(
                    "COLUMN_ALIAS_UNRESOLVED",
                    Severity.WARNING,
                    f"Column alias '{name}' of '{relation.alias}' cannot be mapped to a source "
                    "column because the source columns are unknown; provide a schema catalog.",
                    alias_node,
                )
        if relation.kind is RelationKind.DERIVED:
            relation.derived = QueryLineage(
                lineage.columns, relation.derived.controls if relation.derived else []
            )
            relation.columns = names
            relation.open = False
            return relation
        return Relation(
            alias=relation.alias,
            kind=RelationKind.DERIVED,
            columns=names,
            open=False,
            derived=lineage,
        )

    # ------------------------------------------------------------------ queries

    def query(
        self, node: exp.Expression, parent: Scope | None, ctes: dict[str, _Cte]
    ) -> QueryLineage:
        """Lineage of a query expression (SELECT, set operation, subquery, VALUES)."""
        if isinstance(node, exp.Subquery):
            inner_ctes = self._with(node, parent, ctes)
            return self.query(node.this, parent, inner_ctes)
        if isinstance(node, exp.Paren):
            return self.query(node.this, parent, ctes)
        if isinstance(node, exp.Select):
            return self._select(node, parent, ctes)
        if isinstance(node, exp.SetOperation):
            return self._set_operation(node, parent, ctes)
        if isinstance(node, exp.Values):
            return self._values(node)
        self.report(
            "UNSUPPORTED_CONSTRUCT",
            Severity.WARNING,
            f"Query construct '{type(node).__name__}' is not supported; its lineage is unknown.",
            node,
        )
        return QueryLineage([OutputColumn(WILDCARD_COLUMN, [], wildcard=True)])

    def _values(self, node: exp.Values) -> QueryLineage:
        alias = node.args.get("alias")
        names: list[str] = []
        if isinstance(alias, exp.TableAlias) and alias.columns:
            names = [self.naming.identifier(c) or "" for c in alias.columns]
        else:
            first = node.expressions[0] if node.expressions else None
            width = len(first.expressions) if isinstance(first, exp.Tuple) else 1
            names = [f"column{i + 1}" for i in range(width)]
        return QueryLineage([OutputColumn(n, [], None) for n in names])

    def _set_operation(
        self, node: exp.SetOperation, parent: Scope | None, ctes: dict[str, _Cte]
    ) -> QueryLineage:
        ctes = self._with(node, parent, ctes)
        left = self.query(node.this, parent, ctes)
        right = self.query(node.expression, parent, ctes)
        left_named, right_named = left.named_columns(), right.named_columns()
        if not left.open and not right.open and len(left_named) != len(right_named):
            self.report(
                "COLUMN_COUNT_MISMATCH",
                Severity.WARNING,
                f"The branches of {type(node).__name__.upper()} have {len(left_named)} and "
                f"{len(right_named)} columns; extra columns are ignored.",
                node,
            )
        result = QueryLineage(controls=left.controls + right.controls)
        positional = not left.open and not right.open
        for i, col in enumerate(left_named):
            refs = list(col.refs)
            if positional and i < len(right_named):
                refs.extend(right_named[i].refs)
            result.columns.append(OutputColumn(col.name, refs, None))
        if left.open or right.open:
            refs = left.wildcard_refs() + right.wildcard_refs()
            if not positional:
                for col in right_named:
                    refs.extend(r.with_kind(EdgeKind.UNKNOWN) for r in col.refs)
            result.columns.append(OutputColumn(WILDCARD_COLUMN, refs, wildcard=True))
        return result

    def _with(
        self, node: exp.Expression, parent: Scope | None, ctes: dict[str, _Cte]
    ) -> dict[str, _Cte]:
        with_ = node.args.get("with_")
        if not isinstance(with_, exp.With):
            return ctes
        env = dict(ctes)
        recursive = bool(with_.args.get("recursive"))
        for cte in with_.expressions:
            if not isinstance(cte, exp.CTE):
                continue
            alias = cte.args.get("alias")
            name = self.naming.identifier(alias.this) if alias is not None and alias.this else None
            if not name:
                continue
            dataset_id = self._cte_dataset_id(name)
            body = cte.this
            self_referencing = recursive and any(
                self.naming.table_parts(t) == (name,) for t in body.find_all(exp.Table)
            )
            if self_referencing and isinstance(body, exp.SetOperation):
                lineage = self._recursive_cte(name, dataset_id, body, alias, parent, env)
            else:
                lineage = self.query(body, parent, env)
                lineage = self._rename(lineage, alias)
            env[name] = _Cte(name, dataset_id, lineage)
            self._define(
                dataset_id,
                name,
                DatasetKind.CTE,
                [ColumnSchema(c.name) for c in lineage.named_columns()],
                complete=False,
            )
            self._emit_lineage(lineage, dataset_id, [c.name for c in lineage.columns], cte)
        return env

    def _recursive_cte(
        self,
        name: str,
        dataset_id: str,
        body: exp.SetOperation,
        alias: exp.Expression | None,
        parent: Scope | None,
        env: dict[str, _Cte],
    ) -> QueryLineage:
        anchor = self._rename(self.query(body.this, parent, env), alias)
        env = {**env, name: _Cte(name, dataset_id, anchor)}
        recursive_part = self.query(body.expression, parent, env)
        self.report(
            "RECURSIVE_CTE_PARTIAL",
            Severity.WARNING,
            f"Recursive CTE '{name}': lineage of the anchor and of the recursive member is "
            "recorded, but the dependency of each iteration on the previous one is not.",
            body,
        )
        anchor_named = anchor.named_columns()
        result = QueryLineage(controls=anchor.controls)
        for i, col in enumerate(anchor_named):
            refs = list(col.refs)
            named = recursive_part.named_columns()
            if i < len(named):
                refs.extend(r for r in named[i].refs if r.dataset_id != dataset_id)
            result.columns.append(OutputColumn(col.name, refs, None))
        result.controls.extend(r for r in recursive_part.controls if r.dataset_id != dataset_id)
        if anchor.open:
            result.columns.append(
                OutputColumn(WILDCARD_COLUMN, anchor.wildcard_refs(), wildcard=True)
            )
        return result

    def _rename(self, lineage: QueryLineage, alias: exp.Expression | None) -> QueryLineage:
        if not isinstance(alias, exp.TableAlias) or not alias.columns:
            return lineage
        names = [self.naming.identifier(c) or "" for c in alias.columns]
        named = lineage.named_columns()
        columns = [
            OutputColumn(
                name,
                list(named[i].refs) if i < len(named) else [],
                named[i].expression if i < len(named) else None,
            )
            for i, name in enumerate(names)
        ]
        if lineage.open:
            columns.append(OutputColumn(WILDCARD_COLUMN, lineage.wildcard_refs(), wildcard=True))
        return QueryLineage(columns, lineage.controls)

    def _cte_dataset_id(self, name: str) -> str:
        key = name
        suffix = 2
        while key in self._cte_names:
            key = f"{name}~{suffix}"
            suffix += 1
        self._cte_names.add(key)
        return f"{self.naming.namespace}://{self.tx}/cte/{key}"

    # ------------------------------------------------------------------ SELECT

    def _from_relations(
        self, sources: list[exp.Expression], scope: Scope, ctes: dict[str, _Cte]
    ) -> list[tuple[Relation, exp.Join | None]]:
        result: list[tuple[Relation, exp.Join | None]] = []
        for source in sources:
            join = source if isinstance(source, exp.Join) else None
            node = source.this if join is not None else source
            relation = self._relation(node, scope, ctes)
            if relation is not None:
                scope.relations.append(relation)
                result.append((relation, join))
            # T-SQL UPDATE ... FROM a JOIN b: sqlglot attaches the joins to the table.
            if isinstance(node, exp.Table) and node.args.get("joins"):
                result.extend(self._from_relations(list(node.args["joins"]), scope, ctes))
        return result

    def _relation(
        self, node: exp.Expression, scope: Scope, ctes: dict[str, _Cte]
    ) -> Relation | None:
        alias_node = node.args.get("alias")
        alias = (
            self.naming.identifier(alias_node.this)
            if isinstance(alias_node, exp.TableAlias) and alias_node.this
            else None
        )
        if node.args.get("pivots"):
            self.report(
                "UNSUPPORTED_CONSTRUCT",
                Severity.WARNING,
                "PIVOT/UNPIVOT is not supported; columns read through it are unknown.",
                node,
            )
        if isinstance(node, exp.Table) and isinstance(node.this, exp.Identifier):
            if (
                self.naming.dialect == "oracle"
                and ".".join(self.naming.table_parts(node)).upper() in _DUAL
            ):
                return Relation(
                    alias=alias or "DUAL",
                    kind=RelationKind.DERIVED,
                    columns=[],
                    open=False,
                    derived=QueryLineage(),
                )
            relation = self._table_relation(node, ctes)
            if node.args.get("pivots"):
                relation.open, relation.columns = True, None
            return relation
        if isinstance(node, exp.Subquery):
            lineage = self.query(node, scope.parent, ctes)
            # Rows of a derived table decide the rows of the enclosing query.
            self._pending_controls.extend(lineage.controls)
            relation = Relation(
                alias=alias or "",
                kind=RelationKind.DERIVED,
                columns=[c.name for c in lineage.named_columns()],
                open=lineage.open,
                derived=lineage,
            )
            return self._apply_column_aliases(relation, alias_node)
        if isinstance(node, exp.Values):
            lineage = self._values(node)
            return Relation(
                alias=alias or "",
                kind=RelationKind.DERIVED,
                columns=[c.name for c in lineage.columns],
                open=False,
                derived=lineage,
            )
        # Table functions: UNNEST(...), LATERAL FLATTEN(...), TABLE(...), generate_series(...)
        refs = self._value_refs(node, scope, ctes, base=EdgeKind.TRANSFORM)
        column_aliases: tuple[str, ...] = ()
        if isinstance(alias_node, exp.TableAlias) and alias_node.columns:
            column_aliases = tuple(self.naming.identifier(c) or "" for c in alias_node.columns)
        self.report(
            "TABLE_FUNCTION",
            Severity.INFO,
            f"Table function '{self.sql(node)[:60]}': its columns are derived from its arguments.",
            node,
        )
        return Relation(
            alias=alias or (column_aliases[0] if column_aliases else ""),
            kind=RelationKind.FUNCTION,
            columns=list(column_aliases) or None,
            open=not column_aliases,
            function_refs=[r.with_kind(EdgeKind.TRANSFORM) for r in refs],
            extra_aliases=column_aliases,
        )

    def _select(
        self, node: exp.Select, parent: Scope | None, ctes: dict[str, _Cte]
    ) -> QueryLineage:
        # Controls found in nested queries (derived tables, scalar subqueries) are
        # collected per SELECT, so that they end up on this query's result.
        saved_pending = self._pending_controls
        self._pending_controls = []
        ctes = self._with(node, parent, ctes)
        scope = Scope(parent=parent)
        scope_ctes = ctes
        sources: list[exp.Expression] = []
        from_ = node.args.get("from_")
        if isinstance(from_, exp.From):
            sources.append(from_.this)
        sources.extend(node.args.get("joins") or [])
        for lateral in node.args.get("laterals") or []:
            sources.append(lateral)
        relations = self._from_relations(sources, scope, scope_ctes)

        result = QueryLineage()
        # Join conditions: control lineage.
        for index, (relation, join) in enumerate(relations):
            if join is None:
                continue
            on = join.args.get("on")
            if on is not None:
                result.controls.extend(self._control_refs(on, scope, scope_ctes, EdgeKind.JOIN))
            for using in join.args.get("using") or []:
                name = self.naming.identifier(
                    using if isinstance(using, exp.Identifier) else using.this
                )
                if not name:
                    continue
                left_scope = Scope([r for r, _ in relations[:index]], parent)
                expr_text = f"USING ({name})"
                for target_scope in (left_scope, Scope([relation], parent)):
                    for ref in self._resolve_name(name, target_scope, using, scope_ctes):
                        result.controls.append(
                            Ref(
                                ref.column_id,
                                ref.dataset_id,
                                EdgeKind.JOIN
                                if ref.kind is not EdgeKind.UNKNOWN
                                else EdgeKind.UNKNOWN,
                                expr_text,
                            )
                        )

        # Projections.
        for i, projection in enumerate(node.expressions):
            for out in self._projection(projection, i, scope, scope_ctes):
                result.columns.append(out)
                if not out.wildcard:
                    scope.projection_aliases.setdefault(out.name, out)

        # Row-deciding clauses: control lineage.
        where = node.args.get("where")
        if where is not None:
            result.controls.extend(self._where_controls(where.this, scope, scope_ctes))
        for key in ("having", "qualify"):
            clause = node.args.get(key)
            if clause is not None:
                result.controls.extend(
                    self._control_refs(clause.this, scope, scope_ctes, EdgeKind.FILTER)
                )
        group = node.args.get("group")
        if isinstance(group, exp.Group):
            for item in group.expressions:
                result.controls.extend(
                    self._control_refs(
                        item, scope, scope_ctes, EdgeKind.FILTER, split=False, alias_first=True
                    )
                )
        connect = node.args.get("connect")
        if connect is not None:
            self.report(
                "HIERARCHICAL_QUERY_PARTIAL",
                Severity.WARNING,
                "CONNECT BY: the columns of START WITH / CONNECT BY are recorded as filters; "
                "LEVEL and SYS_CONNECT_BY_PATH values depend on the hierarchy, "
                "which is not modeled.",
                connect,
            )
            for key in ("start", "connect"):
                sub = connect.args.get(key)
                if sub is not None:
                    result.controls.extend(
                        self._control_refs(sub, scope, scope_ctes, EdgeKind.FILTER)
                    )
        limited = any(node.args.get(k) is not None for k in ("limit", "offset", "fetch"))
        order = node.args.get("order")
        if limited and isinstance(order, exp.Order):
            for item in order.expressions:
                result.controls.extend(
                    self._control_refs(
                        item, scope, scope_ctes, EdgeKind.FILTER, split=False, alias_first=True
                    )
                )
        if node.args.get("into") is not None and parent is not None:
            self.report(
                "UNSUPPORTED_CONSTRUCT",
                Severity.WARNING,
                "SELECT INTO inside a subquery is not supported.",
                node,
            )
        result.controls.extend(self._pending_controls)
        self._pending_controls = saved_pending
        return result

    def _projection(
        self, projection: exp.Expression, index: int, scope: Scope, ctes: dict[str, _Cte]
    ) -> list[OutputColumn]:
        if isinstance(projection, exp.Star):
            return self._star(projection, scope.relations, scope, ctes)
        if isinstance(projection, exp.Column) and isinstance(projection.this, exp.Star):
            qualifier = self._qualifier(projection)
            matches = [r for s in scope.chain()[:1] for r in s.relations if r.matches(qualifier)]
            if not matches:
                self.report(
                    "UNRESOLVED_QUALIFIER",
                    Severity.WARNING,
                    f"'{self.sql(projection)}': '{'.'.join(qualifier)}' "
                    "is not a table or alias in scope.",
                    projection,
                )
                return [OutputColumn(WILDCARD_COLUMN, [], wildcard=True)]
            return self._star(projection.this, matches[:1], scope, ctes)
        name = self._output_name(projection, index)
        refs, display = self._value(projection, scope, ctes)
        return [OutputColumn(name, refs, display)]

    def _output_name(self, projection: exp.Expression, index: int) -> str:
        if isinstance(projection, exp.Alias):
            alias = projection.args.get("alias")
            return self.naming.identifier(alias) or f"_col_{index}"
        bare = _unwrap(projection)
        if isinstance(bare, exp.Column):
            return self.naming.identifier(bare.this) or f"_col_{index}"
        return f"_col_{index}"

    def _star(
        self, star: exp.Star, relations: list[Relation], scope: Scope, ctes: dict[str, _Cte]
    ) -> list[OutputColumn]:
        excluded = {
            self.naming.identifier(e.this if isinstance(e, exp.Column) else e)
            for e in star.args.get("except_") or []
        }
        replaced: dict[str, exp.Expression] = {}
        for item in star.args.get("replace") or []:
            if isinstance(item, exp.Alias):
                replaced[self.naming.identifier(item.args.get("alias")) or ""] = item.this
        renamed: dict[str, str] = {}
        for item in star.args.get("rename") or []:
            if isinstance(item, exp.Alias):
                renamed[
                    self.naming.identifier(
                        item.this.this if isinstance(item.this, exp.Column) else item.this
                    )
                    or ""
                ] = self.naming.identifier(item.args.get("alias")) or ""
        outputs: list[OutputColumn] = []
        unresolved: list[str] = []
        for relation in relations:
            for name in relation.columns or []:
                if name in excluded:
                    continue
                if name in replaced:
                    refs, display = self._value(replaced[name], scope, ctes)
                    outputs.append(OutputColumn(renamed.get(name, name), refs, display))
                    continue
                refs, sub = self._in_relation(relation, name, star)
                display = sub if sub is not None else exp.column(name, relation.alias or None)
                text = self.sql(display)
                outputs.append(
                    OutputColumn(
                        renamed.get(name, name), [r.with_expression(text) for r in refs], display
                    )
                )
            if relation.open:
                unresolved.append(
                    ".".join(relation.qualified) if relation.qualified else relation.alias or "?"
                )
                outputs.append(
                    OutputColumn(WILDCARD_COLUMN, self._wildcard_refs(relation, "*"), wildcard=True)
                )
        if unresolved:
            self.report(
                "SELECT_STAR_UNRESOLVED",
                Severity.WARNING,
                f"'*' cannot be expanded: the columns of {', '.join(sorted(unresolved))} "
                "are unknown. "
                "Provide them with --schema (or a CREATE TABLE in the analyzed code).",
                star,
            )
        return outputs

    def _wildcard_refs(self, relation: Relation, expression: str) -> list[Ref]:
        if relation.kind is RelationKind.DERIVED and relation.derived is not None:
            return [
                r.with_kind(EdgeKind.UNKNOWN).with_expression(expression)
                for r in relation.derived.wildcard_refs()
            ]
        if relation.kind is RelationKind.FUNCTION:
            return [
                r.with_kind(EdgeKind.UNKNOWN).with_expression(expression)
                for r in relation.function_refs
            ]
        if relation.dataset_id is not None:
            return [unknown_ref(relation.dataset_id, expression)]
        return []

    # ------------------------------------------------------------------ expressions

    def _value(
        self, expression: exp.Expression, scope: Scope, ctes: dict[str, _Cte]
    ) -> tuple[list[Ref], exp.Expression]:
        """Value lineage of an expression: references plus the display expression."""
        bare = _unwrap(expression)
        base = EdgeKind.DIRECT if isinstance(bare, exp.Column) else EdgeKind.TRANSFORM
        refs = self._value_refs(bare, scope, ctes, base=base)
        display = self._display(bare)
        text = self.sql(display)
        return [r.with_expression(text) for r in refs], display

    def _display(self, node: exp.Expression) -> exp.Expression:
        def substitute(sub: exp.Expression) -> exp.Expression:
            replacement = sub.meta.get("ivotrace_sub") if sub.meta else None
            if isinstance(replacement, exp.Expression):
                inner = replacement.copy()
                if isinstance(inner, (exp.Column, exp.Literal, exp.Func, exp.Paren)):
                    return inner
                return exp.Paren(this=inner)
            return sub

        return node.transform(substitute, copy=True)

    def _value_refs(
        self, node: exp.Expression, scope: Scope, ctes: dict[str, _Cte], *, base: EdgeKind
    ) -> list[Ref]:
        refs: list[Ref] = []
        lambda_params: set[str] = set()

        def visit(sub: exp.Expression, kind: EdgeKind) -> None:
            if isinstance(sub, (exp.Subquery, exp.Select, exp.SetOperation)) and sub is not node:
                inner = self.query(sub, scope, ctes)
                for col in inner.columns:
                    refs.extend(
                        r.with_kind(
                            compose(
                                kind if kind is not EdgeKind.DIRECT else EdgeKind.DIRECT, r.kind
                            )
                        )
                        for r in col.refs
                    )
                self._pending_controls.extend(inner.controls)
                return
            if isinstance(sub, exp.Lambda):
                lambda_params.update(self.naming.identifier(p) or "" for p in sub.expressions)
            if isinstance(sub, exp.Column):
                if isinstance(sub.this, exp.Star):
                    return
                name = self.naming.identifier(sub.this) or ""
                if not sub.table and name in lambda_params:
                    return
                for ref in self._resolve(sub, scope, ctes):
                    refs.append(ref.with_kind(compose(kind, ref.kind)))
                return
            if isinstance(sub, (exp.Window, exp.AggFunc)) or (
                isinstance(sub, exp.Anonymous) and str(sub.this).upper() in _MULTI_ROW_FUNCTIONS
            ):
                kind = EdgeKind.AGGREGATE
            elif kind is EdgeKind.DIRECT and sub is not node:
                kind = EdgeKind.TRANSFORM
            for child in sub.iter_expressions():
                visit(child, kind)

        visit(node, base)
        return refs

    def _control_refs(
        self,
        node: exp.Expression,
        scope: Scope,
        ctes: dict[str, _Cte],
        kind: EdgeKind,
        *,
        split: bool = True,
        alias_first: bool = False,
    ) -> list[Ref]:
        controls: list[Ref] = []
        for part in _conjuncts(node) if split else [node]:
            text = self.sql(part)
            saved = self._pending_controls
            self._pending_controls = []
            self._alias_first = alias_first
            refs = self._value_refs(part, scope, ctes, base=EdgeKind.TRANSFORM)
            self._alias_first = False
            nested = self._pending_controls
            self._pending_controls = saved
            for ref in refs + nested:
                ref_kind = EdgeKind.UNKNOWN if ref.kind is EdgeKind.UNKNOWN else kind
                controls.append(Ref(ref.column_id, ref.dataset_id, ref_kind, text))
        return controls

    def _where_controls(
        self, node: exp.Expression, scope: Scope, ctes: dict[str, _Cte]
    ) -> list[Ref]:
        """Control lineage of a ``WHERE`` clause, one conjunct at a time.

        A join condition written in ``WHERE`` (comma joins, Oracle ``(+)``,
        ``UPDATE ... FROM``, ``DELETE ... USING``) is a ``join``; every other
        condition is a ``filter``.
        """
        controls: list[Ref] = []
        for part in _conjuncts(node):
            kind = EdgeKind.JOIN if self._is_join_condition(part, scope) else EdgeKind.FILTER
            controls.extend(self._control_refs(part, scope, ctes, kind, split=False))
        return controls

    def _is_join_condition(self, part: exp.Expression, scope: Scope) -> bool:
        """Whether a ``WHERE`` conjunct matches rows of two relations of this query block.

        True for a condition with Oracle's ``(+)`` outer-join mark, and for an
        equality between qualified columns of two different relations of
        ``scope``. A correlation with an outer query, an unqualified column or
        any other predicate stays a filter.
        """
        if _has_outer_join_mark(part):
            return True
        part = _unwrap(part)
        if not isinstance(part, exp.EQ):
            return False
        owners: list[int] = []
        for side in (_unwrap(part.this), _unwrap(part.expression)):
            if not isinstance(side, exp.Column):
                return False
            qualifier = self._qualifier(side)
            matching = [
                i for i, r in enumerate(scope.relations) if qualifier and r.matches(qualifier)
            ]
            if len(matching) != 1:
                return False
            owners.append(matching[0])
        return owners[0] != owners[1]

    _pending_controls: list[Ref]
    _alias_first: bool = False

    def _qualifier(self, column: exp.Column) -> tuple[str, ...]:
        parts: list[str] = []
        for key in ("catalog", "db", "table"):
            value = column.args.get(key)
            if value is not None:
                normalized = self.naming.identifier(value, table_part=True)
                if normalized:
                    parts.append(normalized)
        return tuple(parts)

    def _resolve(self, column: exp.Column, scope: Scope, ctes: dict[str, _Cte]) -> list[Ref]:
        name = self.naming.identifier(column.this) or ""
        qualifier = self._qualifier(column)
        if not qualifier:
            return self._resolve_name(name, scope, column, ctes)
        for current in scope.chain():
            for relation in current.relations:
                if relation.matches(qualifier):
                    refs, sub = self._in_relation(relation, name, column)
                    if sub is not None:
                        column.meta["ivotrace_sub"] = sub
                    return refs
        # Struct field access: `col.field` or `alias.col.field`.
        if len(qualifier) >= 1:
            head = qualifier[0]
            for current in scope.chain():
                for relation in current.relations:
                    if len(qualifier) >= 2 and relation.matches((head,)):
                        refs, _ = self._in_relation(relation, qualifier[1], column)
                        return [r.with_kind(compose(EdgeKind.TRANSFORM, r.kind)) for r in refs]
            struct_refs = self._resolve_name(head, scope, column, ctes, report=False)
            if struct_refs:
                return [r.with_kind(compose(EdgeKind.TRANSFORM, r.kind)) for r in struct_refs]
        self.report(
            "UNRESOLVED_QUALIFIER",
            Severity.WARNING,
            f"Column '{self.sql(column)}': '{'.'.join(qualifier)}' "
            "is not a table or alias in scope.",
            column,
        )
        return []

    def _resolve_name(
        self,
        name: str,
        scope: Scope,
        node: exp.Expression,
        ctes: dict[str, _Cte],
        *,
        report: bool = True,
    ) -> list[Ref]:
        if self._alias_first and name in scope.projection_aliases:
            return self._alias_refs(scope.projection_aliases[name])
        if (
            isinstance(node, exp.Column)
            and node.this is not None
            and not node.this.args.get("quoted")
            and self.naming.is_pseudo_column(name)
        ):
            return []
        for current in scope.chain():
            known = [r for r in current.relations if r.has_column(name) is True]
            maybe = [r for r in current.relations if r.has_column(name) is None]
            if len(known) == 1:
                refs, sub = self._in_relation(known[0], name, node)
                if sub is not None:
                    node.meta["ivotrace_sub"] = sub
                return refs
            if len(known) > 1 or (not known and len(maybe) > 1):
                candidates = known or maybe
                if report:
                    self.report(
                        "COLUMN_AMBIGUOUS",
                        Severity.WARNING,
                        f"Column '{name}' could come from "
                        f"{', '.join(sorted(r.alias or '?' for r in candidates))}; "
                        "qualify it or provide a schema catalog. Recorded as unknown.",
                        node,
                    )
                found: list[Ref] = []
                for relation in candidates:
                    if relation.has_column(name) is True and relation.dataset_id:
                        self._column(relation.dataset_id, name)
                        found.append(
                            Ref(
                                column_id(relation.dataset_id, name),
                                relation.dataset_id,
                                EdgeKind.UNKNOWN,
                            )
                        )
                    else:
                        found.extend(self._wildcard_refs(relation, name))
                return found
            if len(maybe) == 1:
                refs, sub = self._in_relation(maybe[0], name, node)
                if sub is not None:
                    node.meta["ivotrace_sub"] = sub
                return refs
            if name in current.projection_aliases:
                return self._alias_refs(current.projection_aliases[name])
        if self.naming.is_pseudo_column(name):
            return []
        if report:
            self.report(
                "COLUMN_NOT_FOUND",
                Severity.WARNING,
                f"Column '{name}' is not provided by any table in scope.",
                node,
            )
        return []

    def _alias_refs(self, output: OutputColumn) -> list[Ref]:
        return list(output.refs)

    def _in_relation(
        self, relation: Relation, name: str, node: exp.Expression
    ) -> tuple[list[Ref], exp.Expression | None]:
        if relation.kind is RelationKind.DATASET and relation.dataset_id is not None:
            if relation.columns is not None and not relation.open and name not in relation.columns:
                self.report(
                    "COLUMN_NOT_IN_SCHEMA",
                    Severity.WARNING,
                    f"Column '{name}' is not in the known columns of '{relation.alias}'; "
                    "the schema catalog may be outdated.",
                    node,
                )
            self._column(relation.dataset_id, name)
            return [
                Ref(column_id(relation.dataset_id, name), relation.dataset_id, EdgeKind.DIRECT)
            ], None
        if relation.kind is RelationKind.DERIVED and relation.derived is not None:
            out = relation.derived.column(name)
            if out is not None:
                return list(out.refs), out.expression
            if relation.open:
                return self._wildcard_refs(relation, name), None
            self.report(
                "COLUMN_NOT_FOUND",
                Severity.WARNING,
                f"Column '{name}' is not produced by subquery '{relation.alias}'.",
                node,
            )
            return [], None
        if relation.kind is RelationKind.FUNCTION:
            return [
                r.with_kind(compose(EdgeKind.TRANSFORM, r.kind)) for r in relation.function_refs
            ], None
        return [], None

    # ------------------------------------------------------------------ emission

    def _emit_lineage(
        self,
        lineage: QueryLineage,
        target_id: str,
        target_columns: list[str | None],
        node: exp.Expression,
    ) -> None:
        """Emit edges from ``lineage`` to ``target_id``; ``None`` target columns are unknown."""
        for i, col in enumerate(lineage.columns):
            target = target_columns[i] if i < len(target_columns) else None
            if col.wildcard or target is None:
                if col.refs or col.wildcard:
                    self._column(target_id, WILDCARD_COLUMN)
                for ref in col.refs:
                    self._edge(
                        ref.with_kind(EdgeKind.UNKNOWN) if not col.wildcard else ref,
                        wildcard_id(target_id),
                    )
                continue
            self._column(target_id, target)
            for ref in col.refs:
                self._edge(ref, column_id(target_id, target))
        for ref in lineage.controls:
            self._edge(ref, target_id, target_type=TargetType.DATASET)
        self._flush_pending(target_id)

    def _flush_pending(self, target_id: str) -> None:
        for ref in self._pending_controls:
            kind = EdgeKind.UNKNOWN if ref.kind is EdgeKind.UNKNOWN else EdgeKind.FILTER
            self._edge(ref.with_kind(kind), target_id, target_type=TargetType.DATASET)
        self._pending_controls = []

    def _edge(self, ref: Ref, target: str, *, target_type: TargetType = TargetType.COLUMN) -> None:
        ds = self._datasets.get(ref.dataset_id)
        if ds is not None:
            col_name = ref.column_id[len(ref.dataset_id) + 1 :]
            self._column(ref.dataset_id, col_name)
        self._edges.append(
            Edge(
                source=ref.column_id,
                target=target,
                target_type=target_type,
                kind=ref.kind,
                expression=ref.expression,
                transformation_id=self.tx,
            )
        )

    def _define(
        self,
        dataset_id: str,
        name: str,
        kind: DatasetKind,
        columns: list[ColumnSchema],
        complete: bool,
    ) -> None:
        draft = self._dataset(dataset_id, name, kind, DatasetOrigin.DEFINED)
        draft.kind = kind
        draft.defined_by.add(self.tx)
        seen: set[str] = set()
        duplicates: set[str] = set()
        for i, col in enumerate(columns):
            if col.name in seen:
                duplicates.add(col.name)
                continue
            seen.add(col.name)
            existing = draft.columns.get(col.name)
            if existing is None:
                draft.columns[col.name] = _ColumnDraft(col.name, col.data_type, i)
            else:
                existing.ordinal = i
                existing.data_type = existing.data_type or col.data_type
        if duplicates:
            self.report(
                "DUPLICATE_COLUMN_NAME",
                Severity.INFO,
                f"{name} has several columns named {', '.join(sorted(duplicates))}; "
                "their lineage is merged into one column.",
            )
        if complete:
            first: dict[str, ColumnSchema] = {}
            for col in columns:
                first.setdefault(col.name, col)
            self._definitions.append(TableSchema(dataset_id, tuple(first.values()), source="code"))

    # ------------------------------------------------------------------ statements

    def analyze(self, node: exp.Expression) -> StatementOutcome:
        self._pending_controls = []
        kind, has_lineage = self._statement(node)
        if not has_lineage:
            for entry in self._coverage:
                entry.transformation_id = None
        datasets = [
            Dataset(
                id=d.id,
                name=d.name,
                kind=d.kind,
                system=self.naming.namespace,
                origin=d.origin,
                columns=[
                    Column(
                        id=column_id(d.id, c.name),
                        name=c.name,
                        data_type=c.data_type,
                        ordinal=c.ordinal,
                    )
                    for c in d.columns.values()
                ],
                defined_by=sorted(d.defined_by),
            )
            for d in self._datasets.values()
        ]
        cte_ids = {d.id for d in self._datasets.values() if d.kind is DatasetKind.CTE}
        return StatementOutcome(
            statement_kind=kind,
            datasets=datasets,
            edges=self._edges,
            coverage=self._coverage,
            sources=sorted(self._sources - self._targets - cte_ids),
            targets=sorted(self._targets),
            definitions=self._definitions,
            has_lineage=has_lineage,
        )

    def _statement(self, node: exp.Expression) -> tuple[str, bool]:
        if isinstance(node, exp.Select) and node.args.get("into") is not None:
            return self._select_into(node), True
        if isinstance(node, (exp.Select, exp.SetOperation, exp.Subquery, exp.Paren)):
            return self._bare_query(node), True
        if isinstance(node, exp.Create):
            return self._create(node)
        if isinstance(node, exp.Insert):
            return self._insert(node), True
        if isinstance(node, exp.Update):
            return self._update(node), True
        if isinstance(node, exp.Merge):
            return self._merge(node), True
        if isinstance(node, exp.Delete):
            return self._delete(node), True
        if isinstance(node, (exp.Execute, exp.ExecuteSql)):
            return self._execute(node), False
        if isinstance(node, exp.Command):
            return self._command(node), False
        return self._ignored(node), False

    def _query_target(self) -> str:
        return f"{self.naming.namespace}://{self.tx}/query"

    def _bare_query(self, node: exp.Expression) -> str:
        lineage = self.query(node, None, {})
        target = self._query_target()
        names = [c.name for c in lineage.named_columns()]
        self._define(
            target,
            f"query at {self.file}:{self.statement.start_line}",
            DatasetKind.QUERY,
            [ColumnSchema(n) for n in names],
            complete=False,
        )
        self._targets.add(target)
        self._emit_lineage(
            lineage, target, [c.name if not c.wildcard else None for c in lineage.columns], node
        )
        return "select"

    def _target_table(self, table: exp.Expression) -> tuple[str, str, DatasetKind]:
        if isinstance(table, exp.Schema):
            table = table.this
        if not isinstance(table, exp.Table):
            raise _Unsupported(f"unsupported target '{self.sql(table)}'")
        parts = self.naming.table_parts(table)
        identifier = table.this
        if (isinstance(identifier, exp.Identifier) and identifier.args.get("temporary")) or parts[
            -1
        ].startswith("#"):
            name = parts[-1] if parts[-1].startswith("#") else f"#{parts[-1]}"
            return self.naming.temp_dataset_id(self.file, name), name, DatasetKind.TEMP
        return self.naming.dataset_id(parts), self.naming.dataset_name(parts), DatasetKind.TABLE

    def _defined_query(
        self,
        node: exp.Expression,
        query: exp.Expression,
        table: exp.Expression,
        kind: DatasetKind,
        column_list: list[str] | None,
    ) -> None:
        lineage = self.query(query, None, {})
        target_id, name, base_kind = self._target_table(table)
        if base_kind is DatasetKind.TEMP:
            kind = DatasetKind.TEMP
        named = lineage.named_columns()
        if column_list is not None:
            if len(column_list) != len(named) and not lineage.open:
                self.report(
                    "COLUMN_COUNT_MISMATCH",
                    Severity.WARNING,
                    f"{len(column_list)} column names for {len(named)} query columns.",
                    node,
                )
            targets: list[str | None] = []
            position = 0
            for col in lineage.columns:
                if col.wildcard:
                    targets.append(None)
                    continue
                targets.append(column_list[position] if position < len(column_list) else None)
                position += 1
            names = column_list
        else:
            targets = [c.name if not c.wildcard else None for c in lineage.columns]
            names = [c.name for c in named]
        self._define(
            target_id, name, kind, [ColumnSchema(n) for n in names], complete=not lineage.open
        )
        self._targets.add(target_id)
        self._emit_lineage(lineage, target_id, targets, node)

    def _select_into(self, node: exp.Select) -> str:
        into = node.args["into"]
        query = node.copy()
        query.set("into", None)
        temporary = bool(into.args.get("temporary"))
        self._defined_query(
            node, query, into.this, DatasetKind.TEMP if temporary else DatasetKind.TABLE, None
        )
        return "select_into"

    def _create(self, node: exp.Create) -> tuple[str, bool]:
        kind_text = str(node.args.get("kind") or "").upper()
        query = node.args.get("expression")
        target = node.this
        properties = node.args.get("properties")
        temporary = bool(properties and properties.find(exp.TemporaryProperty))
        if kind_text in {"TABLE", "VIEW"}:
            column_list: list[str] | None = None
            column_defs: list[ColumnSchema] = []
            if isinstance(target, exp.Schema):
                for item in target.expressions:
                    if isinstance(item, exp.ColumnDef):
                        dtype = item.args.get("kind")
                        column_defs.append(
                            ColumnSchema(
                                self.naming.identifier(item.this) or "",
                                self.sql(dtype) if dtype is not None else None,
                            )
                        )
                    elif isinstance(item, exp.Identifier):
                        column_defs.append(ColumnSchema(self.naming.identifier(item) or ""))
                column_list = [c.name for c in column_defs] if column_defs else None
            kind = (
                DatasetKind.VIEW
                if kind_text == "VIEW"
                else (DatasetKind.TEMP if temporary else DatasetKind.TABLE)
            )
            if isinstance(query, (exp.Select, exp.SetOperation, exp.Subquery, exp.Paren)):
                self._defined_query(node, query, target, kind, column_list)
                return ("create_view" if kind is DatasetKind.VIEW else "create_table_as"), True
            if column_defs:
                target_id, name, base_kind = self._target_table(target)
                self._define(
                    target_id,
                    name,
                    DatasetKind.TEMP if base_kind is DatasetKind.TEMP else kind,
                    column_defs,
                    complete=True,
                )
                self._targets.add(target_id)
                return "create_table", True
        self.report(
            "STATEMENT_IGNORED",
            Severity.INFO,
            f"CREATE {kind_text or '?'} carries no column lineage; ignored.",
            node,
        )
        return f"create_{kind_text.lower() or 'other'}", False

    def _insert(self, node: exp.Insert) -> str:
        target = node.this
        query = node.args.get("expression")
        target_id, name, kind = self._target_table(target)
        self._dataset(target_id, name, kind)
        self._targets.add(target_id)
        column_list: list[str] | None = None
        if isinstance(target, exp.Schema) and target.expressions:
            column_list = [
                self.naming.identifier(c if isinstance(c, exp.Identifier) else c.this) or ""
                for c in target.expressions
            ]
        if column_list is None:
            schema = self.catalog.get(target_id)
            if schema is not None:
                column_list = schema.column_names()
        ctes = self._with(node, None, {})
        if query is None:
            return "insert"
        if isinstance(query, exp.Values):
            for col in column_list or []:
                self._column(target_id, col)
            return "insert_values"
        lineage = self.query(query, None, ctes)
        named = lineage.named_columns()
        if column_list is None:
            self.report(
                "INSERT_TARGET_COLUMNS_UNKNOWN",
                Severity.WARNING,
                f"INSERT INTO {name} has no column list and its columns are unknown: values are "
                "mapped by position, so lineage is recorded as unknown. Add a column list or "
                "describe the table with --schema.",
                node,
            )
            self._emit_lineage(lineage, target_id, [None] * len(lineage.columns), node)
            return "insert_select"
        if not lineage.open and len(column_list) != len(named):
            self.report(
                "COLUMN_COUNT_MISMATCH",
                Severity.WARNING,
                f"INSERT INTO {name}: {len(column_list)} target columns for {len(named)} values.",
                node,
            )
        targets: list[str | None] = []
        position = 0
        after_wildcard = False
        for out in lineage.columns:
            if out.wildcard:
                after_wildcard = True
                targets.append(None)
                continue
            if after_wildcard or position >= len(column_list):
                targets.append(None)
            else:
                targets.append(column_list[position])
            position += 1
        self._emit_lineage(lineage, target_id, targets, node)
        return "insert_select"

    def _target_relation(self, table: exp.Expression, scope: Scope) -> tuple[str, str, Relation]:
        target_id, name, kind = self._target_table(table)
        self._dataset(target_id, name, kind)
        alias_node = table.args.get("alias") if isinstance(table, exp.Table) else None
        alias = (
            self.naming.identifier(alias_node.this)
            if isinstance(alias_node, exp.TableAlias) and alias_node.this
            else None
        )
        schema = self.catalog.get(target_id)
        parts = self.naming.table_parts(table) if isinstance(table, exp.Table) else (name,)
        relation = Relation(
            alias=alias or parts[-1],
            kind=RelationKind.DATASET,
            dataset_id=target_id,
            qualified=self.naming.qualify(parts) if kind is not DatasetKind.TEMP else (name,),
            columns=schema.column_names() if schema else None,
            open=schema is None,
        )
        return target_id, name, relation

    def _update(self, node: exp.Update) -> str:
        ctes = self._with(node, None, {})
        scope = Scope()
        table = node.this
        from_ = node.args.get("from_")
        relations: list[tuple[Relation, exp.Join | None]] = []
        if isinstance(from_, exp.From):
            relations = self._from_relations(
                [from_.this, *(from_.args.get("joins") or [])], scope, ctes
            )
        target_parts = self.naming.table_parts(table) if isinstance(table, exp.Table) else ()
        target_relation: Relation | None = None
        if len(target_parts) == 1:
            for relation, _ in relations:
                if relation.alias == target_parts[0] and relation.dataset_id:
                    target_relation = relation
        if target_relation is None:
            target_id, _, target_relation = self._target_relation(table, scope)
            scope.relations.insert(0, target_relation)
        else:
            target_id = target_relation.dataset_id or ""
        self._targets.add(target_id)
        controls: list[Ref] = []
        for _relation, join in relations:
            if join is not None and join.args.get("on") is not None:
                controls.extend(self._control_refs(join.args["on"], scope, ctes, EdgeKind.JOIN))
        for assignment in node.expressions:
            if not isinstance(assignment, exp.EQ) or not isinstance(assignment.this, exp.Column):
                self.report(
                    "UNSUPPORTED_CONSTRUCT",
                    Severity.WARNING,
                    f"SET clause '{self.sql(assignment)}' is not supported.",
                    assignment,
                )
                continue
            col = self.naming.identifier(assignment.this.this) or ""
            refs, _ = self._value(assignment.expression, scope, ctes)
            self._column(target_id, col)
            for ref in refs:
                self._edge(ref, column_id(target_id, col))
        where = node.args.get("where")
        if where is not None:
            controls.extend(self._where_controls(where.this, scope, ctes))
        for ref in controls:
            self._edge(ref, target_id, target_type=TargetType.DATASET)
        self._flush_pending(target_id)
        return "update"

    def _merge(self, node: exp.Merge) -> str:
        ctes = self._with(node, None, {})
        scope = Scope()
        target_id, name, target_relation = self._target_relation(node.this, scope)
        self._targets.add(target_id)
        scope.relations.append(target_relation)
        using = node.args.get("using")
        if using is not None:
            relation = self._relation(using, scope, ctes)
            if relation is not None:
                scope.relations.append(relation)
        controls: list[Ref] = []
        on = node.args.get("on")
        if on is not None:
            controls.extend(self._control_refs(on, scope, ctes, EdgeKind.JOIN))
        whens = node.args.get("whens")
        for when in whens.expressions if isinstance(whens, exp.Whens) else []:
            condition = when.args.get("condition")
            if condition is not None:
                controls.extend(self._control_refs(condition, scope, ctes, EdgeKind.FILTER))
            then = when.args.get("then")
            if isinstance(then, exp.Update):
                for assignment in then.expressions:
                    if isinstance(assignment, exp.EQ) and isinstance(assignment.this, exp.Column):
                        col = self.naming.identifier(assignment.this.this) or ""
                        refs, _ = self._value(assignment.expression, scope, ctes)
                        self._column(target_id, col)
                        for ref in refs:
                            self._edge(ref, column_id(target_id, col))
            elif isinstance(then, exp.Insert):
                cols = then.this.expressions if isinstance(then.this, exp.Tuple) else []
                values = then.args.get("expression")
                value_list = values.expressions if isinstance(values, exp.Tuple) else []
                if not cols:
                    schema = self.catalog.get(target_id)
                    names = schema.column_names() if schema else []
                else:
                    names = [
                        self.naming.identifier(c.this if isinstance(c, exp.Column) else c) or ""
                        for c in cols
                    ]
                if not names and value_list:
                    self.report(
                        "INSERT_TARGET_COLUMNS_UNKNOWN",
                        Severity.WARNING,
                        f"MERGE INTO {name}: INSERT without column list "
                        "and unknown target columns.",
                        then,
                    )
                for i, value in enumerate(value_list):
                    refs, _ = self._value(value, scope, ctes)
                    if i < len(names):
                        self._column(target_id, names[i])
                        target = column_id(target_id, names[i])
                    else:
                        self._column(target_id, WILDCARD_COLUMN)
                        target = wildcard_id(target_id)
                        refs = [r.with_kind(EdgeKind.UNKNOWN) for r in refs]
                    for ref in refs:
                        self._edge(ref, target)
        for ref in controls:
            self._edge(ref, target_id, target_type=TargetType.DATASET)
        self._flush_pending(target_id)
        return "merge"

    def _delete(self, node: exp.Delete) -> str:
        ctes = self._with(node, None, {})
        scope = Scope()
        target_id, _, target_relation = self._target_relation(node.this, scope)
        self._targets.add(target_id)
        scope.relations.append(target_relation)
        using = node.args.get("using")
        for source in using if isinstance(using, list) else []:
            relation = self._relation(source, scope, ctes)
            if relation is not None:
                scope.relations.append(relation)
        where = node.args.get("where")
        if where is not None:
            for ref in self._where_controls(where.this, scope, ctes):
                self._edge(ref, target_id, target_type=TargetType.DATASET)
        self._flush_pending(target_id)
        return "delete"

    def _execute(self, node: exp.Expression) -> str:
        target = node.this
        if isinstance(node, exp.ExecuteSql) or not isinstance(target, exp.Table):
            self.report(
                "DYNAMIC_SQL",
                Severity.WARNING,
                f"Dynamic SQL '{self.sql(node)[:80]}' is built at run time; its lineage cannot be "
                "analyzed statically.",
                node,
            )
            return "dynamic_sql"
        self.report(
            "PROCEDURE_CALL",
            Severity.WARNING,
            f"Call to procedure '{self.sql(target)}': the lineage of its body is not analyzed.",
            node,
        )
        return "procedure_call"

    def _command(self, node: exp.Command) -> str:
        keyword = str(node.this or "").upper()
        text = self.sql(node)
        if keyword in {"EXEC", "EXECUTE"} or "EXECUTE IMMEDIATE" in text.upper():
            self.report(
                "DYNAMIC_SQL",
                Severity.WARNING,
                f"'{text[:80]}' runs SQL or code that cannot be analyzed statically.",
                node,
            )
            return "dynamic_sql"
        if keyword in _IGNORED_COMMANDS:
            return self._ignored(node)
        self.report(
            "UNSUPPORTED_STATEMENT",
            Severity.WARNING,
            f"Statement '{text[:80]}' is not supported by the SQL parser; "
            "any lineage it carries is lost.",
            node,
        )
        return "unsupported"

    def _ignored(self, node: exp.Expression) -> str:
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", type(node).__name__).upper()
        if isinstance(node, exp.Command):
            name = str(node.this or "command").upper()
        self.report(
            "STATEMENT_IGNORED",
            Severity.INFO,
            f"{name} statement carries no column lineage; ignored.",
            node,
        )
        return name.lower()


_IGNORED_COMMANDS = {
    "SET", "USE", "GRANT", "REVOKE", "COMMIT", "ROLLBACK", "BEGIN", "START", "PRINT", "DECLARE",
    "ANALYZE", "VACUUM", "COMMENT", "SPOOL", "PROMPT", "WHENEVER", "EXIT", "DEFINE", "UNDEFINE",
    "SHOW", "DESCRIBE", "DESC", "ALTER", "DROP", "TRUNCATE", "LOCK", "REFRESH",
}  # fmt: skip
