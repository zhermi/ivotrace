"""Graph fragments produced by parsers, and their merge into a single graph."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from ivotrace.graph.model import (
    Column,
    CoverageEntry,
    Dataset,
    DatasetOrigin,
    Edge,
    Severity,
    Transformation,
)

_ORIGIN_RANK = {DatasetOrigin.DEFINED: 0, DatasetOrigin.CATALOG: 1, DatasetOrigin.REFERENCED: 2}


@dataclass
class GraphFragment:
    """A partial graph: what one parser found in one file (or several merged files)."""

    datasets: list[Dataset] = field(default_factory=list)
    transformations: list[Transformation] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    coverage: list[CoverageEntry] = field(default_factory=list)

    def extend(self, other: GraphFragment) -> None:
        """Append the elements of ``other`` (no deduplication; see :func:`merge_fragments`)."""
        self.datasets.extend(other.datasets)
        self.transformations.extend(other.transformations)
        self.edges.extend(other.edges)
        self.coverage.extend(other.coverage)


def _merge_dataset(into: Dataset, other: Dataset, conflicts: list[CoverageEntry]) -> Dataset:
    """Merge two descriptions of the same dataset; the strongest origin wins."""
    first, second = sorted(
        (into, other), key=lambda d: (_ORIGIN_RANK[d.origin], d.kind.value, d.name)
    )
    columns: dict[str, Column] = {c.id: c.model_copy() for c in first.columns}
    for col in second.columns:
        existing = columns.get(col.id)
        if existing is None:
            columns[col.id] = col.model_copy()
            continue
        if existing.data_type is None:
            existing.data_type = col.data_type
        elif col.data_type is not None and col.data_type.upper() != existing.data_type.upper():
            conflicts.append(
                CoverageEntry(
                    code="SCHEMA_CONFLICT",
                    severity=Severity.INFO,
                    message=(
                        f"Column {col.id} has conflicting types "
                        f"'{existing.data_type}' and '{col.data_type}'; "
                        f"keeping '{existing.data_type}'."
                    ),
                )
            )
        if existing.ordinal is None:
            existing.ordinal = col.ordinal
    return Dataset(
        id=first.id,
        name=first.name,
        kind=first.kind,
        system=first.system,
        origin=first.origin,
        columns=list(columns.values()),
        defined_by=sorted(set(first.defined_by) | set(second.defined_by)),
    )


def merge_fragments(fragments: Iterable[GraphFragment]) -> GraphFragment:
    """Merge fragments into one, deduplicating every element by identity.

    Datasets with the same id are merged (columns are united, the strongest
    origin decides kind and order). Transformations, edges and coverage entries
    that are exactly equal are kept once. The result is in canonical order.
    """
    datasets: dict[str, Dataset] = {}
    transformations: dict[str, Transformation] = {}
    edges: dict[str, Edge] = {}
    coverage: dict[str, CoverageEntry] = {}
    conflicts: list[CoverageEntry] = []

    for fragment in fragments:
        for ds in fragment.datasets:
            existing = datasets.get(ds.id)
            datasets[ds.id] = (
                ds.model_copy(deep=True)
                if existing is None
                else _merge_dataset(existing, ds, conflicts)
            )
        for tx in fragment.transformations:
            transformations.setdefault(tx.id, tx)
        for edge in fragment.edges:
            edges.setdefault(edge.model_dump_json(), edge)
        for entry in fragment.coverage:
            coverage.setdefault(entry.model_dump_json(), entry)
    for entry in conflicts:
        coverage.setdefault(entry.model_dump_json(), entry)

    merged = GraphFragment(
        datasets=list(datasets.values()),
        transformations=list(transformations.values()),
        edges=list(edges.values()),
        coverage=list(coverage.values()),
    )
    canonicalize(merged)
    return merged


def _location_key(entry: CoverageEntry) -> tuple[str, int, int]:
    loc = entry.location
    if loc is None:
        return ("", 0, 0)
    return (loc.file, loc.start_line, loc.end_line)


def canonicalize(fragment: GraphFragment) -> None:
    """Sort every list of ``fragment`` in place, in the canonical order of the format."""
    for ds in fragment.datasets:
        ds.columns.sort(key=lambda c: (c.ordinal is None, c.ordinal or 0, c.name))
        ds.defined_by.sort()
    fragment.datasets.sort(key=lambda d: d.id)
    for tx in fragment.transformations:
        tx.targets.sort()
        tx.sources.sort()
    fragment.transformations.sort(
        key=lambda t: (t.source_location.file, t.source_location.start_line, t.id)
    )
    fragment.edges.sort(
        key=lambda e: (e.target, e.source, e.kind.value, e.transformation_id, e.expression or "")
    )
    fragment.coverage.sort(
        key=lambda c: (*_location_key(c), c.code, c.message, c.transformation_id or "")
    )
