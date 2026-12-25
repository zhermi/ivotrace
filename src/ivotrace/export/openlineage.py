"""Export the provenance graph as OpenLineage run events.

One ``COMPLETE`` RunEvent is produced per transformation. Output datasets carry
the ``schema`` and ``columnLineage`` facets; CTEs are internal to a statement,
so their hops are collapsed into the lineage from physical inputs to outputs.

Edge kinds map to OpenLineage transformation types as follows:

============  ===========  ==============
IvoTrace      type         subtype
============  ===========  ==============
direct        DIRECT       IDENTITY
transform     DIRECT       TRANSFORMATION
aggregate     DIRECT       AGGREGATION
filter        INDIRECT     FILTER
join          INDIRECT     JOIN
unknown       INDIRECT     UNKNOWN
============  ===========  ==============
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from ivotrace import __version__
from ivotrace.graph.model import (
    Dataset,
    DatasetKind,
    Edge,
    EdgeKind,
    ProvenanceGraph,
    TargetType,
    Transformation,
)
from ivotrace.resolve.scope import compose

OPENLINEAGE_SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
SCHEMA_FACET_URL = (
    "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"
)
COLUMN_LINEAGE_FACET_URL = (
    "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
    "#/$defs/ColumnLineageDatasetFacet"
)
SQL_FACET_URL = "https://openlineage.io/spec/facets/1-1-0/SQLJobFacet.json#/$defs/SQLJobFacet"
DEFAULT_PRODUCER = f"urn:ivotrace:{__version__}"
DEFAULT_JOB_NAMESPACE = "ivotrace"

_TRANSFORMATION_TYPES = {
    EdgeKind.DIRECT: ("DIRECT", "IDENTITY"),
    EdgeKind.TRANSFORM: ("DIRECT", "TRANSFORMATION"),
    EdgeKind.AGGREGATE: ("DIRECT", "AGGREGATION"),
    EdgeKind.FILTER: ("INDIRECT", "FILTER"),
    EdgeKind.JOIN: ("INDIRECT", "JOIN"),
    EdgeKind.UNKNOWN: ("INDIRECT", "UNKNOWN"),
}

_RUN_NAMESPACE = uuid.UUID("5b0f3f8e-6d1c-4b8a-9a63-1f0e6c2d7a41")


def _split_id(dataset: Dataset, namespaces: Mapping[str, str]) -> tuple[str, str]:
    scheme, _, path = dataset.id.partition("://")
    return namespaces.get(scheme, scheme), path or dataset.name


def _transformation(kind: EdgeKind, expression: str | None) -> dict[str, Any]:
    type_, subtype = _TRANSFORMATION_TYPES[kind]
    item: dict[str, Any] = {"type": type_, "subtype": subtype, "masking": False}
    if expression:
        item["description"] = expression
    return item


class _Collapser:
    """Follows edges through the CTEs of one transformation back to external sources."""

    def __init__(self, edges: list[Edge], internal: set[str], column_dataset: Mapping[str, str]):
        self.internal = internal
        self.column_dataset = column_dataset
        self.into_column: dict[str, list[Edge]] = defaultdict(list)
        self.into_dataset: dict[str, list[Edge]] = defaultdict(list)
        for edge in edges:
            if edge.target_type is TargetType.DATASET:
                self.into_dataset[edge.target].append(edge)
            else:
                self.into_column[edge.target].append(edge)

    def _dataset_of(self, column_id: str) -> str:
        return self.column_dataset.get(column_id) or column_id.rsplit("#", 1)[0]

    def sources(
        self, target: str, seen: frozenset[str] = frozenset()
    ) -> list[tuple[str, EdgeKind, str | None]]:
        """External ``(source column, kind, expression)`` feeding column ``target``."""
        result: list[tuple[str, EdgeKind, str | None]] = []
        for edge in self.into_column.get(target, []):
            if self._dataset_of(edge.source) in self.internal and edge.source not in seen:
                for source, kind, _ in self.sources(edge.source, seen | {edge.source}):
                    result.append((source, compose(edge.kind, kind), edge.expression))
            elif self._dataset_of(edge.source) not in self.internal:
                result.append((edge.source, edge.kind, edge.expression))
        return result

    def controls(
        self, dataset_id: str, seen: frozenset[str] = frozenset()
    ) -> list[tuple[str, EdgeKind, str | None]]:
        """External columns controlling the rows of ``dataset_id`` (through its internal inputs)."""
        result: list[tuple[str, EdgeKind, str | None]] = []
        for edge in self.into_dataset.get(dataset_id, []):
            source_ds = self._dataset_of(edge.source)
            if source_ds in self.internal:
                for source, _, _ in self.sources(edge.source, seen):
                    result.append((source, edge.kind, edge.expression))
            else:
                result.append((edge.source, edge.kind, edge.expression))
        # Rows of a CTE read by this dataset control its rows too.
        internal_inputs = {
            self._dataset_of(e.source)
            for edges in self.into_column.values()
            for e in edges
            if self._dataset_of(e.source) in self.internal
        } | {
            self._dataset_of(e.source)
            for e in self.into_dataset.get(dataset_id, [])
            if self._dataset_of(e.source) in self.internal
        }
        for internal in sorted(internal_inputs - seen):
            result.extend(self.controls(internal, seen | {internal}))
        return result


def to_events(
    graph: ProvenanceGraph,
    *,
    producer: str = DEFAULT_PRODUCER,
    job_namespace: str = DEFAULT_JOB_NAMESPACE,
    dataset_namespaces: Mapping[str, str] | None = None,
    event_time: str | None = None,
) -> list[dict[str, Any]]:
    """Return one OpenLineage ``RunEvent`` per transformation, in canonical order."""
    namespaces = dict(dataset_namespaces or {})
    datasets = {d.id: d for d in graph.datasets}
    column_dataset = {c.id: d.id for d in graph.datasets for c in d.columns}
    edges_by_tx: dict[str, list[Edge]] = defaultdict(list)
    for edge in graph.edges:
        edges_by_tx[edge.transformation_id].append(edge)
    when = (
        event_time
        or graph.metadata.generated_at
        or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    events = []
    for tx in graph.transformations:
        events.append(
            _event(
                tx,
                edges_by_tx[tx.id],
                datasets,
                column_dataset,
                namespaces,
                producer,
                job_namespace,
                when,
                graph,
            )
        )
    return events


def _schema_facet(dataset: Dataset, producer: str) -> dict[str, Any]:
    fields = []
    for col in dataset.columns:
        if col.name == "*":
            continue
        item: dict[str, Any] = {"name": col.name}
        if col.data_type:
            item["type"] = col.data_type
        fields.append(item)
    return {"_producer": producer, "_schemaURL": SCHEMA_FACET_URL, "fields": fields}


def _input_field(
    source: str,
    kind: EdgeKind,
    expression: str | None,
    datasets: Mapping[str, Dataset],
    column_dataset: Mapping[str, str],
    namespaces: Mapping[str, str],
) -> dict[str, Any]:
    dataset_id = column_dataset.get(source) or source.rsplit("#", 1)[0]
    ds = datasets[dataset_id]
    namespace, name = _split_id(ds, namespaces)
    return {
        "namespace": namespace,
        "name": name,
        "field": source[len(dataset_id) + 1 :],
        "transformations": [_transformation(kind, expression)],
    }


def _event(
    tx: Transformation,
    edges: list[Edge],
    datasets: Mapping[str, Dataset],
    column_dataset: Mapping[str, str],
    namespaces: Mapping[str, str],
    producer: str,
    job_namespace: str,
    when: str,
    graph: ProvenanceGraph,
) -> dict[str, Any]:
    internal = {
        d.id for d in datasets.values() if d.kind is DatasetKind.CTE and tx.id in d.defined_by
    }
    collapser = _Collapser(edges, internal, column_dataset)
    inputs = []
    for source_id in tx.sources:
        ds = datasets.get(source_id)
        if ds is None or ds.kind in (DatasetKind.CTE, DatasetKind.QUERY):
            continue
        namespace, name = _split_id(ds, namespaces)
        inputs.append(
            {
                "namespace": namespace,
                "name": name,
                "facets": {"schema": _schema_facet(ds, producer)},
            }
        )
    outputs = []
    for target_id in tx.targets:
        ds = datasets.get(target_id)
        if ds is None or ds.kind in (DatasetKind.CTE, DatasetKind.QUERY):
            continue
        fields: dict[str, Any] = {}
        for col in ds.columns:
            sources = collapser.sources(col.id)
            if not sources:
                continue
            unique = sorted(set(sources), key=lambda s: (s[0], s[1].value, s[2] or ""))
            fields[col.name] = {
                "inputFields": [
                    _input_field(s, k, e, datasets, column_dataset, namespaces)
                    for s, k, e in unique
                ]
            }
        controls = sorted(
            set(collapser.controls(target_id)), key=lambda s: (s[0], s[1].value, s[2] or "")
        )
        facets: dict[str, Any] = {"schema": _schema_facet(ds, producer)}
        lineage: dict[str, Any] = {
            "_producer": producer,
            "_schemaURL": COLUMN_LINEAGE_FACET_URL,
            "fields": fields,
        }
        if controls:
            lineage["dataset"] = [
                _input_field(s, k, e, datasets, column_dataset, namespaces) for s, k, e in controls
            ]
        facets["columnLineage"] = lineage
        namespace, name = _split_id(ds, namespaces)
        outputs.append({"namespace": namespace, "name": name, "facets": facets})
    loc = tx.source_location
    run_seed = f"{tx.id}:{graph.metadata.source_commit or ''}:{when}"
    return {
        "eventType": "COMPLETE",
        "eventTime": when,
        "producer": producer,
        "schemaURL": OPENLINEAGE_SCHEMA_URL,
        "run": {"runId": str(uuid.uuid5(_RUN_NAMESPACE, run_seed))},
        "job": {
            "namespace": job_namespace,
            "name": f"{loc.file}#{tx.id}",
            "facets": {
                "sql": {"_producer": producer, "_schemaURL": SQL_FACET_URL, "query": tx.sql},
            },
        },
        "inputs": inputs,
        "outputs": outputs,
    }


def dumps_events(events: list[dict[str, Any]], *, lines: bool = False) -> str:
    """Serialize events as a JSON array, or one event per line (``lines=True``)."""
    if lines:
        return "".join(json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n" for e in events)
    return json.dumps(events, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
