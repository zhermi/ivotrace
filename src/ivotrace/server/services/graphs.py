"""Store a provenance graph in the database and read it back.

Each graph is stored twice: in the normalized ``graph_*`` tables, for search
and traversal, and as its canonical ``lineage.json`` compressed with gzip,
for exports. Both give back the same graph: serializing either one yields
the bytes that were stored.
"""

from __future__ import annotations

import gzip
import hashlib
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from ivotrace.graph.model import (
    FORMAT_VERSION,
    Column,
    CoverageEntry,
    Dataset,
    Edge,
    FileInfo,
    Metadata,
    ProvenanceGraph,
    SourceLocation,
    Transformation,
)
from ivotrace.graph.serialize import GraphFormatError, dumps, loads
from ivotrace.server.db.models import (
    GraphColumn,
    GraphCoverage,
    GraphDataset,
    GraphEdge,
    GraphFile,
    GraphSnapshot,
    GraphTransformation,
)

_GRAPH_TABLES = (
    GraphColumn,
    GraphCoverage,
    GraphDataset,
    GraphEdge,
    GraphFile,
    GraphTransformation,
    GraphSnapshot,
)


class GraphNotFoundError(LookupError):
    """The scan has no stored graph."""


def compress(text: str) -> bytes:
    """Gzip ``text`` reproducibly: no timestamp or file name in the header."""
    return gzip.compress(text.encode("utf-8"), compresslevel=6, mtime=0)


def _location(row: GraphTransformation | GraphCoverage) -> SourceLocation | None:
    if row.file is None or row.start_line is None or row.end_line is None:
        return None
    return SourceLocation(
        file=row.file,
        start_line=row.start_line,
        end_line=row.end_line,
        statement_index=row.statement_index,
    )


def _insert(session: Session, table: type[Any], rows: list[dict[str, Any]]) -> None:
    if rows:
        session.execute(insert(table), rows)


def store_graph(session: Session, scan_id: str, graph: ProvenanceGraph) -> None:
    """Store ``graph`` as the graph of scan ``scan_id``, replacing any previous one.

    The caller owns the transaction: nothing is committed here.
    """
    delete_graph(session, scan_id)
    text = dumps(graph)
    data = compress(text)
    metadata = graph.metadata.model_dump(mode="json", exclude={"files"})
    session.add(
        GraphSnapshot(
            scan_id=scan_id,
            format_version=graph.format_version,
            metadata_json=metadata,
            sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            size=len(text.encode("utf-8")),
            data=data,
        )
    )
    session.flush()
    _insert(
        session,
        GraphFile,
        [{"scan_id": scan_id, **f.model_dump(mode="json")} for f in graph.metadata.files],
    )
    _insert(
        session,
        GraphDataset,
        [
            {
                "scan_id": scan_id,
                "id": d.id,
                "name": d.name,
                "kind": d.kind.value,
                "system": d.system,
                "origin": d.origin.value,
                "defined_by": list(d.defined_by),
            }
            for d in graph.datasets
        ],
    )
    _insert(
        session,
        GraphColumn,
        [
            {
                "scan_id": scan_id,
                "id": c.id,
                "dataset_id": d.id,
                "name": c.name,
                "data_type": c.data_type,
                "ordinal": c.ordinal,
            }
            for d in graph.datasets
            for c in d.columns
        ],
    )
    _insert(
        session,
        GraphTransformation,
        [
            {
                "scan_id": scan_id,
                "id": t.id,
                "parser": t.parser,
                "statement_kind": t.statement_kind,
                "targets": list(t.targets),
                "sources": list(t.sources),
                "file": t.source_location.file,
                "start_line": t.source_location.start_line,
                "end_line": t.source_location.end_line,
                "statement_index": t.source_location.statement_index,
                "sql": t.sql,
            }
            for t in graph.transformations
        ],
    )
    _insert(
        session,
        GraphEdge,
        [
            {
                "scan_id": scan_id,
                "source": e.source,
                "target": e.target,
                "target_type": e.target_type.value,
                "kind": e.kind.value,
                "expression": e.expression,
                "transformation_id": e.transformation_id,
            }
            for e in graph.edges
        ],
    )
    _insert(
        session,
        GraphCoverage,
        [
            {
                "scan_id": scan_id,
                "code": c.code,
                "severity": c.severity.value,
                "message": c.message,
                "file": c.location.file if c.location else None,
                "start_line": c.location.start_line if c.location else None,
                "end_line": c.location.end_line if c.location else None,
                "statement_index": c.location.statement_index if c.location else None,
                "transformation_id": c.transformation_id,
                "parser": c.parser,
            }
            for c in graph.coverage
        ],
    )


def delete_graph(session: Session, scan_id: str) -> None:
    """Remove the stored graph of a scan, if any."""
    for table in _GRAPH_TABLES:
        session.execute(delete(table).where(table.scan_id == scan_id))


def _snapshot(session: Session, scan_id: str) -> GraphSnapshot:
    snapshot = session.get(GraphSnapshot, scan_id)
    if snapshot is None:
        raise GraphNotFoundError(f"scan {scan_id} has no stored graph")
    return snapshot


def load_snapshot_text(session: Session, scan_id: str) -> str:
    """The canonical ``lineage.json`` of a scan, exactly as it was stored."""
    return gzip.decompress(_snapshot(session, scan_id).data).decode("utf-8")


def load_snapshot(session: Session, scan_id: str) -> ProvenanceGraph:
    """The graph of a scan, read from its snapshot."""
    return loads(load_snapshot_text(session, scan_id))


def load_graph(session: Session, scan_id: str) -> ProvenanceGraph:
    """The graph of a scan, rebuilt from the normalized tables."""
    snapshot = _snapshot(session, scan_id)
    if snapshot.format_version != FORMAT_VERSION:
        raise GraphFormatError(
            f"scan {scan_id} stores graph format {snapshot.format_version}; "
            f"this IvoTrace reads version {FORMAT_VERSION}"
        )

    def rows(table: type[Any]) -> list[Any]:
        return list(session.scalars(select(table).where(table.scan_id == scan_id)))

    columns: dict[str, list[Column]] = {}
    for c in rows(GraphColumn):
        columns.setdefault(c.dataset_id, []).append(
            Column(id=c.id, name=c.name, data_type=c.data_type, ordinal=c.ordinal)
        )
    files = [
        FileInfo(
            path=f.path,
            sha256=f.sha256,
            size=f.size,
            parser=f.parser,
            dialect=f.dialect,
            encoding=f.encoding,
            statements=f.statements,
        )
        for f in rows(GraphFile)
    ]
    transformations = []
    for t in rows(GraphTransformation):
        location = _location(t)
        assert location is not None
        transformations.append(
            Transformation(
                id=t.id,
                parser=t.parser,
                statement_kind=t.statement_kind,
                targets=t.targets,
                sources=t.sources,
                source_location=location,
                sql=t.sql,
            )
        )
    return ProvenanceGraph(
        format_version=FORMAT_VERSION,
        metadata=Metadata.model_validate({**snapshot.metadata_json, "files": files}),
        datasets=[
            Dataset(
                id=d.id,
                name=d.name,
                kind=d.kind,
                system=d.system,
                origin=d.origin,
                columns=columns.get(d.id, []),
                defined_by=d.defined_by,
            )
            for d in rows(GraphDataset)
        ],
        transformations=transformations,
        edges=[
            Edge(
                source=e.source,
                target=e.target,
                target_type=e.target_type,
                kind=e.kind,
                expression=e.expression,
                transformation_id=e.transformation_id,
            )
            for e in rows(GraphEdge)
        ],
        coverage=[
            CoverageEntry(
                code=c.code,
                severity=c.severity,
                message=c.message,
                location=_location(c),
                transformation_id=c.transformation_id,
                parser=c.parser,
            )
            for c in rows(GraphCoverage)
        ],
    )
