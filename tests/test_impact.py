from __future__ import annotations

from pathlib import Path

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
from ivotrace.graph.model import EdgeKind, ProvenanceGraph
from ivotrace.scanner import ScanOptions, scan

from .conftest import write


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


def _kinds(kinds: set[EdgeKind]) -> list[str]:
    return sorted(k.value for k in kinds)


def test_path_kinds_cover_the_whole_path(warehouse_graph: ProvenanceGraph) -> None:
    reached = _reached(warehouse_graph, "raw.orders.amount", Direction.DOWNSTREAM)
    revenue = reached[("mart.revenue", "revenue")]
    # The last hop copies the CTE column; the SUM happens one hop earlier.
    assert _kinds(revenue.kinds) == ["direct"]
    assert _kinds(revenue.path_kinds) == ["aggregate", "direct"]
    assert revenue.category is PathCategory.VALUE


def test_path_kinds_union_value_and_control_paths(warehouse_graph: ProvenanceGraph) -> None:
    reached = _reached(warehouse_graph, "raw.orders.status", Direction.DOWNSTREAM)
    revenue = reached[("mart.revenue", "revenue")]
    # status filters the summed rows (filter, aggregate) and the joined keys (join).
    assert _kinds(revenue.path_kinds) == ["aggregate", "direct", "filter", "join"]
    assert revenue.category is PathCategory.CONTROL


def test_path_kinds_respect_the_depth_limit(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "chain",
        {
            "chain.sql": (
                "CREATE TABLE s.t2 AS SELECT a FROM s.t1;\n"
                "CREATE TABLE s.t3 AS SELECT t1.a FROM s.t1 AS t1 JOIN s.t2 AS t2 ON t2.a > 0;\n"
            )
        },
    )
    graph = scan(folder, ScanOptions())
    # s.t1.a -> s.t3.a in one hop (direct), and in two hops through the join on s.t2.a.
    unlimited = _reached(graph, "s.t1.a", Direction.DOWNSTREAM)
    assert _kinds(unlimited[("s.t3", "a")].path_kinds) == ["direct", "join"]
    limited = _reached(graph, "s.t1.a", Direction.DOWNSTREAM, depth=1)
    assert _kinds(limited[("s.t3", "a")].path_kinds) == ["direct"]


def test_text_output_shows_path_kinds(warehouse_graph: ProvenanceGraph) -> None:
    index = LineageIndex(warehouse_graph)
    result = impact(index, index.find_column("raw.orders.amount"), Direction.DOWNSTREAM)
    rows = [line.split() for line in format_text(result, index).splitlines()]
    assert ["revenue", "depth", "3", "value", "[aggregate,direct]"] in rows


def test_unknown_columns_reach_the_known_columns_of_their_table(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "star",
        {
            "load.sql": (
                "INSERT INTO stg.orders SELECT * FROM src.orders;\n"
                "INSERT INTO dwh.orders (amount) SELECT o.amount FROM stg.orders o;\n"
            )
        },
    )
    graph = scan(folder, ScanOptions())
    # src.orders.* feeds stg.orders.*, which may be stg.orders.amount: unknown, not lost.
    downstream = _reached(graph, "src.orders.*", Direction.DOWNSTREAM)
    assert downstream[("dwh.orders", "amount")].category is PathCategory.UNKNOWN
    upstream = _reached(graph, "dwh.orders.amount", Direction.UPSTREAM)
    assert upstream[("stg.orders", "amount")].category is PathCategory.VALUE
    assert upstream[("src.orders", "*")].category is PathCategory.UNKNOWN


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
