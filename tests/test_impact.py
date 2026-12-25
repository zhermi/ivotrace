from __future__ import annotations

import pytest

from ivotrace.analysis.coverage import summarize
from ivotrace.analysis.impact import (
    Direction,
    ImpactLookupError,
    LineageIndex,
    PathCategory,
    format_text,
    impact,
)
from ivotrace.graph.model import ProvenanceGraph


def _reached(graph: ProvenanceGraph, column: str, direction: Direction, depth: int | None = None):  # type: ignore[no-untyped-def]
    index = LineageIndex(graph)
    result = impact(index, index.find_column(column), direction, depth)
    return {
        (index.datasets[n.dataset_id].name, index.column_name.get(n.id)): n for n in result.nodes
    }


def test_downstream_value_and_control(warehouse_graph: ProvenanceGraph) -> None:
    reached = _reached(warehouse_graph, "raw.orders.status", Direction.DOWNSTREAM)
    # status filters stg.paid, so every downstream column is affected through its rows.
    assert reached[("stg.paid", "status")].category is PathCategory.VALUE
    assert reached[("stg.paid", "amount")].category is PathCategory.CONTROL
    assert reached[("mart.revenue", "revenue")].category is PathCategory.CONTROL


def test_upstream_depths(warehouse_graph: ProvenanceGraph) -> None:
    reached = _reached(warehouse_graph, "mart.revenue.revenue", Direction.UPSTREAM)
    assert reached[("raw.orders", "amount")].category is PathCategory.VALUE
    assert reached[("raw.orders", "amount")].depth == 3  # orders -> paid -> CTE -> mart
    assert reached[("raw.customers", "id")].category is PathCategory.CONTROL


def test_depth_limit(warehouse_graph: ProvenanceGraph) -> None:
    reached = _reached(warehouse_graph, "raw.orders.amount", Direction.DOWNSTREAM, depth=1)
    assert {k[0] for k in reached} == {"stg.paid"}


def test_unknown_columns_propagate_as_unknown(warehouse_graph: ProvenanceGraph) -> None:
    index = LineageIndex(warehouse_graph)
    start = index.find_column("legacy.unknown.*")
    result = impact(index, start, Direction.DOWNSTREAM)
    assert {n.category for n in result.nodes} == {PathCategory.UNKNOWN}
    assert "query" in format_text(result, index, show_intermediate=True)


def test_lookup_errors(warehouse_graph: ProvenanceGraph) -> None:
    index = LineageIndex(warehouse_graph)
    with pytest.raises(ImpactLookupError, match=r"TABLE\.COLUMN"):
        index.find_column("amount")
    with pytest.raises(ImpactLookupError, match=r"did you mean: raw\.orders"):
        index.dataset_ids("order")
    with pytest.raises(ImpactLookupError, match="known columns: amount"):
        index.find_column("orders.nope")
    assert index.dataset_ids("RAW.ORDERS") == ["ansi://raw.orders"]
    assert index.dataset_ids("orders") == ["ansi://raw.orders"]


def test_coverage_summary(warehouse_graph: ProvenanceGraph) -> None:
    summary = summarize(warehouse_graph)
    assert (summary.statements, summary.complete, summary.partial) == (5, 4, 1)
    assert summary.percent == 80.0
