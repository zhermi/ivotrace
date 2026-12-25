"""Example IvoTrace parser plugin: column mappings described in a CSV file.

Many migration projects keep a spreadsheet of "source column -> target column"
rules. This parser turns such a file into lineage. File format
(``*.mapping.csv``, UTF-8, with a header line)::

    source_table,source_column,target_table,target_column,rule
    crm.customers,id,dw.customer_dim,customer_key,
    crm.customers,first_name,dw.customer_dim,full_name,first_name || ' ' || last_name

An empty rule means the value is copied as is (``direct``), anything else is a
``transform``. Rows that cannot be read are reported in the coverage.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from ivotrace.graph import (
    Column,
    CoverageEntry,
    Dataset,
    DatasetKind,
    DatasetOrigin,
    Edge,
    EdgeKind,
    Severity,
    SourceLocation,
    Transformation,
)
from ivotrace.graph.ids import column_id, transformation_id
from ivotrace.parsers import ParseContext, ParseResult

REQUIRED = ["source_table", "source_column", "target_table", "target_column"]


class MappingParser:
    """Lineage from CSV mapping sheets."""

    def __init__(self) -> None:
        self.name = "mapping-csv"
        self.file_patterns = ["*.mapping.csv"]

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        namespace = context.namespace or "mapping"
        file = context.relative_path
        result = ParseResult()
        reader = csv.DictReader(io.StringIO(text))
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            # Never raise for unsupported input: report it with its location.
            result.coverage.append(
                CoverageEntry(
                    code="MAPPING_HEADER_INVALID",
                    severity=Severity.ERROR,
                    message=f"missing column(s) {', '.join(missing)} in the header line",
                    location=SourceLocation(file=file, start_line=1, end_line=1),
                    parser=self.name,
                )
            )
            return result

        datasets: dict[str, Dataset] = {}

        def dataset(table: str, column: str) -> str:
            dataset_id = f"{namespace}://{table.strip().lower()}"
            ds = datasets.setdefault(
                dataset_id,
                Dataset(
                    id=dataset_id,
                    name=table.strip().lower(),
                    kind=DatasetKind.TABLE,
                    system=namespace,
                    origin=DatasetOrigin.REFERENCED,
                ),
            )
            col_id = column_id(dataset_id, column.strip().lower())
            if all(c.id != col_id for c in ds.columns):
                ds.columns.append(Column(id=col_id, name=column.strip().lower()))
            return col_id

        rows = list(reader)
        result.statements = len(rows)
        for index, row in enumerate(rows):
            line = index + 2  # the header is line 1
            location = SourceLocation(
                file=file, start_line=line, end_line=line, statement_index=index
            )
            if not all((row.get(c) or "").strip() for c in REQUIRED):
                result.coverage.append(
                    CoverageEntry(
                        code="MAPPING_ROW_INCOMPLETE",
                        severity=Severity.WARNING,
                        message="row skipped: a table or column name is empty",
                        location=location,
                        parser=self.name,
                    )
                )
                continue
            source = dataset(row["source_table"], row["source_column"])
            target = dataset(row["target_table"], row["target_column"])
            rule = (row.get("rule") or "").strip()
            tx_id = transformation_id(file, ",".join(row[c] for c in REQUIRED), index)
            result.transformations.append(
                Transformation(
                    id=tx_id,
                    parser=self.name,
                    statement_kind="mapping",
                    targets=[target.rsplit("#", 1)[0]],
                    sources=[source.rsplit("#", 1)[0]],
                    source_location=location,
                    sql=rule or row["source_column"],
                )
            )
            result.edges.append(
                Edge(
                    source=source,
                    target=target,
                    kind=EdgeKind.TRANSFORM if rule else EdgeKind.DIRECT,
                    expression=rule or None,
                    transformation_id=tx_id,
                )
            )
        result.datasets.extend(datasets.values())
        return result
