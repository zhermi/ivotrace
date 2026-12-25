from __future__ import annotations

import json
import random

import pytest

from ivotrace.graph import (
    Column,
    CoverageEntry,
    Dataset,
    DatasetKind,
    DatasetOrigin,
    Edge,
    EdgeKind,
    GraphFormatError,
    GraphFragment,
    Metadata,
    ProvenanceGraph,
    Severity,
    SourceLocation,
    Transformation,
    dumps,
    loads,
    merge_fragments,
)
from ivotrace.graph.ids import column_id, transformation_id


def _dataset(origin: DatasetOrigin, kind: DatasetKind, *cols: tuple[str, str | None]) -> Dataset:
    return Dataset(
        id="postgres://sales.orders",
        name="sales.orders",
        kind=kind,
        system="postgres",
        origin=origin,
        columns=[
            Column(id=column_id("postgres://sales.orders", n), name=n, data_type=t) for n, t in cols
        ],
    )


def _sample_fragment() -> GraphFragment:
    loc = SourceLocation(file="a.sql", start_line=1, end_line=2, statement_index=0)
    tx = Transformation(
        id=transformation_id("a.sql", "select 1"),
        parser="sql",
        statement_kind="select",
        targets=["query://x"],
        sources=["postgres://sales.orders"],
        source_location=loc,
        sql="SELECT 1",
    )
    edges = [
        Edge(
            source=f"postgres://t#c{i}",
            target="query://x#y",
            kind=EdgeKind.DIRECT,
            transformation_id=tx.id,
        )
        for i in range(5)
    ]
    cov = [
        CoverageEntry(code=f"C{i}", severity=Severity.WARNING, message="m", location=loc)
        for i in range(3)
    ]
    ds = _dataset(DatasetOrigin.REFERENCED, DatasetKind.TABLE, ("b", None), ("a", None))
    return GraphFragment(datasets=[ds], transformations=[tx], edges=edges, coverage=cov)


def _graph(fragment: GraphFragment) -> ProvenanceGraph:
    return ProvenanceGraph(
        metadata=Metadata(ivotrace_version="test"),
        datasets=fragment.datasets,
        transformations=fragment.transformations,
        edges=fragment.edges,
        coverage=fragment.coverage,
    )


def test_transformation_id_is_whitespace_insensitive_and_stable() -> None:
    a = transformation_id("a.sql", "SELECT  a\n FROM t")
    assert a == transformation_id("a.sql", "SELECT a FROM t")
    assert a != transformation_id("b.sql", "SELECT a FROM t")
    assert a != transformation_id("a.sql", "SELECT a FROM t", occurrence=1)
    assert a.startswith("tx_")
    assert len(a) == 19


def test_dumps_is_independent_of_input_order() -> None:
    fragment = _sample_fragment()
    reference = dumps(_graph(fragment))
    rng = random.Random(42)
    for _ in range(5):
        shuffled = _sample_fragment()
        rng.shuffle(shuffled.edges)
        rng.shuffle(shuffled.coverage)
        for ds in shuffled.datasets:
            rng.shuffle(ds.columns)
        assert dumps(_graph(shuffled)) == reference


def test_dumps_round_trip() -> None:
    graph = _graph(_sample_fragment())
    text = dumps(graph)
    assert text.endswith("\n")
    assert dumps(loads(text)) == text


def test_merge_prefers_strongest_origin_and_unites_columns() -> None:
    referenced = _dataset(DatasetOrigin.REFERENCED, DatasetKind.TABLE, ("amount", None))
    defined = _dataset(DatasetOrigin.DEFINED, DatasetKind.VIEW, ("id", "INT"))
    defined.defined_by = ["tx_1"]
    merged = merge_fragments(
        [GraphFragment(datasets=[referenced]), GraphFragment(datasets=[defined])]
    )
    (ds,) = merged.datasets
    assert ds.kind is DatasetKind.VIEW
    assert ds.origin is DatasetOrigin.DEFINED
    assert [c.name for c in ds.columns] == ["amount", "id"]
    assert ds.defined_by == ["tx_1"]


def test_merge_reports_type_conflicts() -> None:
    a = _dataset(DatasetOrigin.CATALOG, DatasetKind.TABLE, ("amount", "NUMERIC"))
    b = _dataset(DatasetOrigin.DEFINED, DatasetKind.TABLE, ("amount", "INT"))
    merged = merge_fragments([GraphFragment(datasets=[a]), GraphFragment(datasets=[b])])
    assert merged.datasets[0].columns[0].data_type == "INT"
    assert [c.code for c in merged.coverage] == ["SCHEMA_CONFLICT"]


def test_merge_deduplicates_identical_elements() -> None:
    merged = merge_fragments([_sample_fragment(), _sample_fragment()])
    assert len(merged.edges) == 5
    assert len(merged.coverage) == 3
    assert len(merged.transformations) == 1


def test_columns_sorted_by_ordinal_then_name() -> None:
    ds = _dataset(DatasetOrigin.DEFINED, DatasetKind.TABLE, ("z", None), ("a", None), ("m", None))
    ds.columns[0].ordinal = 0
    ds.columns[2].ordinal = 1
    merged = merge_fragments([GraphFragment(datasets=[ds])])
    assert [c.name for c in merged.datasets[0].columns] == ["z", "m", "a"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not valid JSON"),
        ("{}", "missing 'format_version'"),
        ('{"format_version": 99}', "unsupported format_version"),
        ('{"format_version": 1}', "invalid provenance graph"),
    ],
)
def test_loads_rejects_invalid_input(text: str, message: str) -> None:
    with pytest.raises(GraphFormatError, match=message):
        loads(text)


def test_serialized_keys_are_sorted() -> None:
    data = json.loads(dumps(_graph(_sample_fragment())))
    assert list(data) == sorted(data)


def test_published_json_schema_is_up_to_date() -> None:
    from pathlib import Path

    from ivotrace.graph.schema import graph_json_schema_text

    path = Path(__file__).resolve().parent.parent / "docs" / "graph-format.schema.json"
    assert path.read_text(encoding="utf-8") == graph_json_schema_text(), (
        "docs/graph-format.schema.json is outdated: run scripts/gen_schema.py"
    )


def test_scanned_graph_validates_against_published_schema(warehouse_graph) -> None:  # type: ignore[no-untyped-def]
    import json

    from jsonschema import Draft202012Validator

    from ivotrace.graph.schema import graph_json_schema

    Draft202012Validator(graph_json_schema()).validate(json.loads(dumps(warehouse_graph)))
