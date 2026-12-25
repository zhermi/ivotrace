"""Built-in SQL parser, based on sqlglot."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from ivotrace.graph.ids import collapse_whitespace, transformation_id
from ivotrace.graph.model import CoverageEntry, Severity, SourceLocation, Transformation
from ivotrace.parsers.base import ParseContext, ParseResult
from ivotrace.parsers.sql.dialects import (
    SUPPORTED_DIALECTS,
    Naming,
    canonical_dialect,
    sqlglot_dialect,
)
from ivotrace.parsers.sql.lineage import StatementAnalyzer
from ivotrace.parsers.sql.plsql import BlockContents, extract_block_statements
from ivotrace.parsers.sql.splitter import (
    RawStatement,
    split_statements,
    split_tsql_without_semicolons,
)
from ivotrace.resolve.catalog import Catalog, build_catalog

__all__ = ["SUPPORTED_DIALECTS", "SqlParser"]

_DYNAMIC_SQL = re.compile(r"\bEXECUTE\s+IMMEDIATE\b|\bEXEC(?:UTE)?\s*\(|\bsp_executesql\b", re.I)


_TOKEN_REPR = re.compile(r"<Token token_type: [^,]+, text: (.*?), line: \d+.*?>")
# sqlglot names the first missing argument it finds while iterating over a set, so the
# keyword changes from one process to the next: keep only the expression type.
_MISSING_KEYWORD = re.compile(r"Required keyword: '[^']*' missing for <class '(?:[\w.]+\.)?(\w+)'>")


def _clean_message(message: str) -> str:
    """Replace sqlglot token dumps by the token text."""
    message = _MISSING_KEYWORD.sub(lambda m: f"incomplete {m.group(1)} expression", message)
    return _TOKEN_REPR.sub(lambda m: f"'{m.group(1)}'", message)


class _ParseFailure:
    def __init__(self, line: int, message: str) -> None:
        self.line = line
        self.message = message


class SqlParser:
    """Column-level lineage of SQL scripts (ANSI, PostgreSQL, Oracle, T-SQL, DuckDB...)."""

    def __init__(self) -> None:
        self.name = "sql"
        self.file_patterns = ["*.sql", "*.ddl", "*.dml"]
        self._catalogs: dict[tuple[int, str, str, str | None], tuple[Naming, Catalog]] = {}

    # ------------------------------------------------------------------ setup

    def _base_catalog(
        self, context: ParseContext, dialect: str, namespace: str
    ) -> tuple[Naming, Catalog]:
        default_schema = context.options.get("default_schema")
        key = (id(context.catalog), dialect, namespace, default_schema)
        cached = self._catalogs.get(key)
        if cached is not None:
            return cached
        raw = context.catalog
        schema = default_schema or (raw.get("default_schema") if raw else None)
        naming = Naming(dialect, namespace, None if schema is None else str(schema))
        catalog = build_catalog(
            raw,
            to_dataset_id=naming.dataset_id_from_text,
            normalize_column=naming.normalize,
            default_schema=naming.default_schema,
        )
        self._catalogs[key] = (naming, catalog)
        return naming, catalog

    # ------------------------------------------------------------------ parsing

    def _parse(
        self, statement: RawStatement, dialect: str
    ) -> exp.Expression | _ParseFailure | None:
        logger = logging.getLogger("sqlglot")
        level = logger.level
        logger.setLevel(logging.CRITICAL)
        try:
            nodes = [n for n in sqlglot.parse(statement.text, read=sqlglot_dialect(dialect)) if n]
        except ParseError as exc:
            error = exc.errors[0] if exc.errors else {}
            line = statement.start_line + max(int(error.get("line") or 1), 1) - 1
            description = _clean_message(str(error.get("description") or exc).splitlines()[0])
            return _ParseFailure(line, description)
        except TokenError as exc:
            return _ParseFailure(statement.start_line, str(exc).splitlines()[0])
        except Exception as exc:  # sqlglot may raise anything on exotic input
            return _ParseFailure(statement.start_line, f"{type(exc).__name__}: {exc}")
        finally:
            logger.setLevel(level)
        if not nodes:
            return None
        if len(nodes) > 1:
            return _ParseFailure(statement.start_line, "several statements without separator")
        node: exp.Expression = nodes[0]  # type: ignore[assignment]
        return node

    def _parse_with_fallback(
        self, statement: RawStatement, dialect: str
    ) -> list[tuple[RawStatement, exp.Expression | _ParseFailure | None]]:
        parsed = self._parse(statement, dialect)
        if not isinstance(parsed, _ParseFailure) or dialect != "tsql":
            return [(statement, parsed)]
        pieces = split_tsql_without_semicolons(statement, dialect)
        if len(pieces) == 1:
            return [(statement, parsed)]
        results = [(piece, self._parse(piece, dialect)) for piece in pieces]
        if any(isinstance(node, _ParseFailure) for _, node in results):
            return [(statement, parsed)]
        return results

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        dialect = canonical_dialect(context.dialect)
        namespace = context.namespace or dialect
        naming, base_catalog = self._base_catalog(context, dialect, namespace)
        catalog = base_catalog.with_definitions(context.definitions.values())
        file = context.relative_path
        result = ParseResult(dialect=dialect)
        occurrences: Counter[str] = Counter()
        index = 0

        def location(start: int, end: int, statement_index: int | None) -> SourceLocation:
            return SourceLocation(
                file=file, start_line=start, end_line=end, statement_index=statement_index
            )

        def analyze(statement: RawStatement) -> None:
            nonlocal catalog, index
            for piece, node in self._parse_with_fallback(statement, dialect):
                if node is None:
                    continue
                current = index
                index += 1
                if isinstance(node, _ParseFailure):
                    result.coverage.append(
                        CoverageEntry(
                            code="PARSE_ERROR",
                            severity=Severity.ERROR,
                            message=f"Syntax not understood by the {dialect} SQL parser: "
                            f"{node.message}. Check the dialect (--dialect).",
                            location=location(node.line, node.line, current),
                            parser=self.name,
                        )
                    )
                    continue
                key = collapse_whitespace(piece.text)
                tx_id = transformation_id(file, piece.text, occurrences[key])
                occurrences[key] += 1
                analyzer = StatementAnalyzer(
                    naming=naming,
                    catalog=catalog,
                    file=file,
                    statement=piece,
                    statement_index=current,
                    transformation_id=tx_id,
                    parser_name=self.name,
                )
                try:
                    outcome = analyzer.analyze(node)
                except Exception as exc:  # never crash on unsupported code: report it
                    result.coverage.append(
                        CoverageEntry(
                            code="ANALYSIS_FAILED",
                            severity=Severity.ERROR,
                            message="Statement could not be analyzed "
                            f"({type(exc).__name__}: {exc}).",
                            location=location(piece.start_line, piece.end_line, current),
                            parser=self.name,
                        )
                    )
                    continue
                result.coverage.extend(outcome.coverage)
                if not outcome.has_lineage:
                    continue
                result.datasets.extend(outcome.datasets)
                result.edges.extend(outcome.edges)
                result.transformations.append(
                    Transformation(
                        id=tx_id,
                        parser=self.name,
                        statement_kind=outcome.statement_kind,
                        targets=outcome.targets,
                        sources=outcome.sources,
                        source_location=location(piece.start_line, piece.end_line, current),
                        sql=self._normalized_sql(node, piece, dialect),
                    )
                )
                if outcome.definitions:
                    result.definitions.extend(outcome.definitions)
                    catalog = catalog.with_definitions(outcome.definitions)

        for raw in split_statements(text, dialect):
            if not raw.procedural:
                analyze(raw)
                continue
            contents = extract_block_statements(raw, dialect)
            self._report_procedural(raw, index, location, result, contents)
            index += 1
            for statement in contents.statements if contents else []:
                analyze(statement)
        result.statements = index
        return result

    def _normalized_sql(self, node: exp.Expression, statement: RawStatement, dialect: str) -> str:
        try:
            return node.sql(dialect=sqlglot_dialect(dialect), pretty=True)
        except Exception:
            return statement.text

    def _report_procedural(
        self,
        raw: RawStatement,
        index: int,
        make: Callable[[int, int, int | None], SourceLocation],
        result: ParseResult,
        contents: BlockContents | None,
    ) -> None:
        if contents is None:
            message = (
                "Procedural block (PL/SQL or T-SQL): its statements are not analyzed by "
                "the SQL parser yet."
            )
        else:
            message = (
                "Anonymous PL/SQL block: its control flow (conditions, loops, exception "
                "handlers) and variables are not analyzed; its "
                f"{len(contents.statements)} static SQL statement(s) are."
            )
        result.coverage.append(
            CoverageEntry(
                code="PROCEDURAL_BLOCK",
                severity=Severity.WARNING,
                message=message,
                location=make(raw.start_line, raw.end_line, index),
                parser=self.name,
            )
        )
        for use in contents.variable_uses if contents else []:
            if use.kind == "query":
                detail = "A query inside the block feeds PL/SQL variables or a cursor"
            else:
                detail = f"This statement uses PL/SQL variables ({', '.join(use.names)})"
            result.coverage.append(
                CoverageEntry(
                    code="PLSQL_VARIABLE",
                    severity=Severity.WARNING,
                    message=f"{detail}; lineage through variables is not analyzed, so the "
                    "statement is skipped instead of guessed.",
                    location=make(use.line, use.line, index),
                    parser=self.name,
                )
            )
        for match in _DYNAMIC_SQL.finditer(raw.text):
            line = raw.start_line + raw.text.count("\n", 0, match.start())
            result.coverage.append(
                CoverageEntry(
                    code="DYNAMIC_SQL",
                    severity=Severity.WARNING,
                    message=f"Dynamic SQL ('{match.group(0)}') is built at run time; its lineage "
                    "cannot be analyzed statically.",
                    location=make(line, line, index),
                    parser=self.name,
                )
            )
