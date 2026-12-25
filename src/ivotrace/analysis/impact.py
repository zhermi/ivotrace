"""Upstream and downstream impact analysis on the provenance graph."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ivotrace.graph.ids import wildcard_id
from ivotrace.graph.model import (
    Dataset,
    DatasetKind,
    Edge,
    EdgeKind,
    ProvenanceGraph,
    TargetType,
)


class Direction(StrEnum):
    UPSTREAM = "upstream"
    DOWNSTREAM = "downstream"


class PathCategory(StrEnum):
    """How sure and how strong the dependency is, from the weakest edge on the best path."""

    VALUE = "value"
    """Only value edges (direct, transform, aggregate): the values themselves flow."""
    CONTROL = "control"
    """At least one filter/join edge: the rows are affected, not necessarily the values."""
    UNKNOWN = "unknown"
    """At least one unknown edge: the dependency is possible but not proven."""


_CATEGORY_ORDER = (PathCategory.VALUE, PathCategory.CONTROL, PathCategory.UNKNOWN)


def _edge_category(edge: Edge) -> PathCategory:
    if edge.kind is EdgeKind.UNKNOWN:
        return PathCategory.UNKNOWN
    if edge.kind.is_control:
        return PathCategory.CONTROL
    return PathCategory.VALUE


class ImpactLookupError(LookupError):
    """Raised when a table or column cannot be found, with suggestions."""


class LineageIndex:
    """Adjacency lists over a graph, for traversal."""

    def __init__(self, graph: ProvenanceGraph) -> None:
        self.graph = graph
        self.datasets: dict[str, Dataset] = {d.id: d for d in graph.datasets}
        self.column_dataset: dict[str, str] = {}
        self.column_name: dict[str, str] = {}
        for ds in graph.datasets:
            for col in ds.columns:
                self.column_dataset[col.id] = ds.id
                self.column_name[col.id] = col.name
        self.out_edges: dict[str, list[Edge]] = defaultdict(list)
        self.in_column: dict[str, list[Edge]] = defaultdict(list)
        self.in_dataset: dict[str, list[Edge]] = defaultdict(list)
        for edge in graph.edges:
            self.out_edges[edge.source].append(edge)
            if edge.target_type is TargetType.DATASET:
                self.in_dataset[edge.target].append(edge)
            else:
                self.in_column[edge.target].append(edge)

    def columns_of(self, dataset_id: str) -> list[str]:
        ds = self.datasets.get(dataset_id)
        return [c.id for c in ds.columns] if ds else []

    def find_datasets(self, query: str) -> list[Dataset]:
        """Datasets whose id or qualified name matches ``query`` (case-insensitive)."""
        if query in self.datasets:
            return [self.datasets[query]]
        lowered = query.lower()
        exact = [d for d in self.graph.datasets if d.name.lower() == lowered]
        if exact:
            return exact
        return [
            d
            for d in self.graph.datasets
            if d.name.lower().endswith("." + lowered) and d.kind not in (DatasetKind.CTE,)
        ]

    def find_column(self, query: str) -> list[str]:
        """Column ids matching ``TABLE.COLUMN`` or a full column id."""
        if query in self.column_dataset:
            return [query]
        if "." not in query:
            raise ImpactLookupError(f"column must be written TABLE.COLUMN, got '{query}'")
        table, column = query.rsplit(".", 1)
        datasets = self.find_datasets(table)
        if not datasets:
            raise ImpactLookupError(self._not_found("table", table))
        found = [c.id for d in datasets for c in d.columns if c.name.lower() == column.lower()]
        if not found:
            names = sorted({c.name for d in datasets for c in d.columns})
            raise ImpactLookupError(
                f"column '{column}' not found in {', '.join(d.name for d in datasets)}; "
                f"known columns: {', '.join(names) or '(none)'}"
            )
        return found

    def _not_found(self, what: str, name: str) -> str:
        lowered = name.lower().rsplit(".", 1)[-1]
        similar = sorted(
            d.name
            for d in self.graph.datasets
            if lowered in d.name.lower() and d.kind is not DatasetKind.CTE
        )[:5]
        hint = f"; did you mean: {', '.join(similar)}" if similar else ""
        return f"{what} '{name}' not found in the lineage graph{hint}"

    def dataset_ids(self, query: str) -> list[str]:
        found = self.find_datasets(query)
        if not found:
            raise ImpactLookupError(self._not_found("table", query))
        return [d.id for d in found]


@dataclass
class ImpactNode:
    """A column or dataset reached by the traversal."""

    id: str
    type: str
    dataset_id: str
    depth: int
    category: PathCategory
    kinds: set[EdgeKind] = field(default_factory=set)
    """Kinds of the edges entering this node."""
    path_kinds: set[EdgeKind] = field(default_factory=set)
    """Kinds of every edge on every path from the start to this node, within the depth limit."""
    transformations: set[str] = field(default_factory=set)

    def to_dict(self, index: LineageIndex) -> dict[str, Any]:
        ds = index.datasets.get(self.dataset_id)
        return {
            "id": self.id,
            "type": self.type,
            "dataset": self.dataset_id,
            "dataset_name": ds.name if ds else self.dataset_id,
            "dataset_kind": ds.kind.value if ds else None,
            "column": index.column_name.get(self.id) if self.type == "column" else None,
            "depth": self.depth,
            "category": self.category.value,
            "edge_kinds": sorted(k.value for k in self.kinds),
            "path_kinds": sorted(k.value for k in self.path_kinds),
            "transformations": sorted(self.transformations),
        }


@dataclass
class ImpactResult:
    direction: Direction
    start: list[str]
    max_depth: int | None
    nodes: list[ImpactNode]

    def to_dict(self, index: LineageIndex) -> dict[str, Any]:
        return {
            "direction": self.direction.value,
            "start": sorted(self.start),
            "max_depth": self.max_depth,
            "nodes": [n.to_dict(index) for n in self.nodes],
        }


def _neighbours(index: LineageIndex, node: str, direction: Direction) -> list[tuple[Edge, str]]:
    """Edges leaving ``node`` in ``direction``, with the node they lead to."""
    result: list[tuple[Edge, str]] = []
    # The placeholder column '*' stands for the unknown columns of its dataset, which may
    # be any of its known columns: a hop between '*' and a known column of the same
    # dataset is possible but unproven, so it is followed as 'unknown' both ways.
    dataset_id = index.column_dataset.get(node)
    related: list[str] = []
    if dataset_id:
        wildcard = wildcard_id(dataset_id)
        related = (
            [c for c in index.columns_of(dataset_id) if c != wildcard]
            if node == wildcard
            else [wildcard]
        )
    if direction is Direction.DOWNSTREAM:
        for source in [node, *related]:
            for edge in index.out_edges.get(source, []):
                hop = edge if source == node else edge.model_copy(update={"kind": EdgeKind.UNKNOWN})
                result.append((hop, hop.target))
    else:
        for edge in index.in_column.get(node, []):
            result.append((edge, edge.source))
        if dataset_id:
            for edge in index.in_dataset.get(dataset_id, []):
                result.append((edge, edge.source))
        for column in related:
            for edge in index.in_column.get(column, []):
                result.append((edge.model_copy(update={"kind": EdgeKind.UNKNOWN}), edge.source))
    return result


def _hops(index: LineageIndex, node: str, direction: Direction) -> list[tuple[Edge, list[str]]]:
    """Edges leaving ``node`` in ``direction``, with every node each one reaches.

    Downstream, an edge targeting a dataset (a control edge on its rows) also
    reaches all of the dataset's columns.
    """
    hops: list[tuple[Edge, list[str]]] = []
    for edge, neighbour in _neighbours(index, node, direction):
        reached = [neighbour]
        if edge.target_type is TargetType.DATASET and direction is Direction.DOWNSTREAM:
            reached = [neighbour, *index.columns_of(neighbour)]
        hops.append((edge, reached))
    return hops


def _path_kinds(
    index: LineageIndex, start: list[str], direction: Direction, max_depth: int | None
) -> dict[str, set[EdgeKind]]:
    """Union of the edge kinds over all paths from ``start`` to each reached node.

    The search walks (node, kinds so far) states in breadth-first order, so each
    state is first seen with its smallest hop count and ``max_depth`` applies to
    every path, not only to the shortest one. Kinds form a small finite set, so
    the search ends even on cyclic graphs.
    """
    start_set = set(start)
    result: dict[str, set[EdgeKind]] = defaultdict(set)
    empty: frozenset[EdgeKind] = frozenset()
    seen: set[tuple[str, frozenset[EdgeKind]]] = {(s, empty) for s in start}
    queue: deque[tuple[str, frozenset[EdgeKind], int]] = deque((s, empty, 0) for s in start)
    while queue:
        current, kinds, hops = queue.popleft()
        if max_depth is not None and hops >= max_depth:
            continue
        for edge, reached in _hops(index, current, direction):
            next_kinds = kinds | {edge.kind}
            for target in reached:
                if target in start_set:
                    continue
                result[target] |= next_kinds
                state = (target, next_kinds)
                if target not in index.datasets and state not in seen:
                    seen.add(state)
                    queue.append((target, next_kinds, hops + 1))
    return result


def impact(
    index: LineageIndex,
    start: list[str],
    direction: Direction,
    max_depth: int | None = None,
) -> ImpactResult:
    """Traverse the graph from ``start`` (column ids) in ``direction``.

    A control edge reaching a dataset (downstream) affects all of its columns.
    Each node gets the minimal depth and the best path category: a node reached
    through value edges only is ``value``, otherwise ``control``, otherwise ``unknown``.
    It also gets the kinds of the edges entering it and the kinds found on all
    paths leading to it.
    """
    nodes: dict[str, ImpactNode] = {}
    start_set = set(start)
    for allowed in range(len(_CATEGORY_ORDER)):
        allowed_categories = set(_CATEGORY_ORDER[: allowed + 1])
        category = _CATEGORY_ORDER[allowed]
        depth_of: dict[str, int] = dict.fromkeys(start, 0)
        queue: deque[str] = deque(start)
        while queue:
            current = queue.popleft()
            depth = depth_of[current]
            if max_depth is not None and depth >= max_depth:
                continue
            for edge, reached in _hops(index, current, direction):
                if _edge_category(edge) not in allowed_categories:
                    continue
                for target in reached:
                    if target in start_set:
                        continue
                    is_dataset = target in index.datasets
                    node = nodes.get(target)
                    if node is None:
                        node = ImpactNode(
                            id=target,
                            type="dataset" if is_dataset else "column",
                            dataset_id=target
                            if is_dataset
                            else index.column_dataset.get(target, target),
                            depth=depth + 1,
                            category=category,
                        )
                        nodes[target] = node
                    node.depth = min(node.depth, depth + 1)
                    node.kinds.add(edge.kind)
                    node.transformations.add(edge.transformation_id)
                    if target not in depth_of and not is_dataset:
                        depth_of[target] = depth + 1
                        queue.append(target)
    for node_id, kinds in _path_kinds(index, start, direction, max_depth).items():
        nodes[node_id].path_kinds = kinds
    ordered = sorted(nodes.values(), key=lambda n: (n.depth, n.dataset_id, n.type, n.id))
    return ImpactResult(direction, start, max_depth, ordered)


def format_text(
    result: ImpactResult, index: LineageIndex, *, show_intermediate: bool = False
) -> str:
    """Human-readable impact report, grouped by dataset."""
    by_dataset: dict[str, list[ImpactNode]] = defaultdict(list)
    for node in result.nodes:
        by_dataset[node.dataset_id].append(node)
    start_names = ", ".join(sorted(_label(index, s) for s in result.start))
    verb = "depends on" if result.direction is Direction.UPSTREAM else "affects"
    lines = [f"{start_names} {verb}:"]
    shown = 0
    for dataset_id in sorted(by_dataset, key=lambda d: (min(n.depth for n in by_dataset[d]), d)):
        ds = index.datasets.get(dataset_id)
        if ds and ds.kind in (DatasetKind.CTE, DatasetKind.QUERY) and not show_intermediate:
            continue
        shown += 1
        kind = ds.kind.value if ds else "?"
        lines.append(f"  {ds.name if ds else dataset_id} ({kind})")
        for node in sorted(by_dataset[dataset_id], key=lambda n: (n.type != "dataset", n.id)):
            label = "(rows)" if node.type == "dataset" else index.column_name.get(node.id, node.id)
            kinds = ",".join(sorted(k.value for k in node.path_kinds))
            lines.append(f"    {label:<30} depth {node.depth}  {node.category.value:<8} [{kinds}]")
    if shown == 0:
        lines.append("  (nothing)")
    return "\n".join(lines) + "\n"


def _label(index: LineageIndex, node_id: str) -> str:
    dataset_id = index.column_dataset.get(node_id)
    if dataset_id is None:
        ds = index.datasets.get(node_id)
        return ds.name if ds else node_id
    ds = index.datasets[dataset_id]
    return f"{ds.name}.{index.column_name[node_id]}"
