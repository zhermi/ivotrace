from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ivotrace.export.html import render_html
from ivotrace.export.openlineage import to_events
from ivotrace.graph.model import ProvenanceGraph
from ivotrace.scanner import ScanOptions, scan

from .conftest import write

FIXTURES = Path(__file__).parent / "fixtures" / "openlineage"


def _registry() -> Registry:
    resources = []
    for path in sorted(FIXTURES.glob("*.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


def _validator(schema_file: str, definition: str) -> Draft202012Validator:
    base = json.loads((FIXTURES / schema_file).read_text(encoding="utf-8"))["$id"]
    return Draft202012Validator({"$ref": f"{base}#/$defs/{definition}"}, registry=_registry())


RUN_EVENT = _validator("OpenLineage.json", "RunEvent")
SCHEMA_FACET = _validator("SchemaDatasetFacet.json", "SchemaDatasetFacet")
COLUMN_LINEAGE_FACET = _validator("ColumnLineageDatasetFacet.json", "ColumnLineageDatasetFacet")


def _errors(validator: Draft202012Validator, instance: Any) -> list[str]:
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(instance)]


def test_events_validate_against_openlineage_schemas(warehouse_graph: ProvenanceGraph) -> None:
    events = to_events(warehouse_graph, event_time="2026-01-01T00:00:00Z")
    assert len(events) == len(warehouse_graph.transformations)
    for event in events:
        assert not _errors(RUN_EVENT, event)
        for dataset in event["inputs"] + event["outputs"]:
            assert not _errors(SCHEMA_FACET, dataset["facets"]["schema"])
        for dataset in event["outputs"]:
            assert not _errors(COLUMN_LINEAGE_FACET, dataset["facets"]["columnLineage"])


def test_column_lineage_collapses_ctes(warehouse_graph: ProvenanceGraph) -> None:
    events = to_events(warehouse_graph, event_time="2026-01-01T00:00:00Z")
    (mart,) = [o for e in events for o in e["outputs"] if o["name"] == "mart.revenue"]
    revenue = mart["facets"]["columnLineage"]["fields"]["revenue"]["inputFields"]
    assert [(f["name"], f["field"]) for f in revenue] == [("stg.paid", "amount")]
    assert revenue[0]["transformations"][0]["subtype"] == "AGGREGATION"
    controls = {
        (f["name"], f["field"], f["transformations"][0]["subtype"])
        for f in mart["facets"]["columnLineage"]["dataset"]
    }
    assert ("raw.customers", "id", "JOIN") in controls
    assert ("stg.paid", "customer_id", "JOIN") in controls  # through the CTE
    assert ("stg.paid", "customer_id", "FILTER") in controls  # GROUP BY inside the CTE
    names = {d["name"] for e in events for d in e["inputs"] + e["outputs"]}
    assert not any("/cte/" in n or n.endswith("/query") for n in names)


def test_events_are_deterministic(warehouse_graph: ProvenanceGraph) -> None:
    first = to_events(warehouse_graph, event_time="2026-01-01T00:00:00Z")
    second = to_events(warehouse_graph, event_time="2026-01-01T00:00:00Z")
    assert first == second


def test_html_is_self_contained(warehouse_graph: ProvenanceGraph) -> None:
    html = render_html(warehouse_graph)
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html)
    assert "@import" not in html
    assert not re.search(r"url\(\s*['\"]?https?:", html)
    assert "fetch(" not in html
    assert "XMLHttpRequest" not in html
    match = re.search(
        r'<script id="ivotrace-data" type="application/json">(.*?)</script>', html, re.S
    )
    assert match is not None
    payload = json.loads(match.group(1))
    assert payload["summary"]["statements"] == 5
    assert len(payload["graph"]["datasets"]) == len(warehouse_graph.datasets)


def test_html_escapes_embedded_sql(tmp_path: Path) -> None:
    folder = write(tmp_path / "x", {"a.sql": "SELECT '</script><b>x</b>' AS s FROM t;\n"})
    html = render_html(scan(folder, ScanOptions()))
    data = html.split('<script id="ivotrace-data" type="application/json">', 1)[1]
    data = data.split("</script>", 1)[0]
    assert "<b>" not in data
    assert "</script>" in json.loads(data)["graph"]["transformations"][0]["sql"]


@pytest.mark.parametrize("case", ["cte_nested", "merge_upsert", "tsql_batches_temp"])
def test_corpus_events_validate(case: str) -> None:
    from ivotrace.corpus import load_case, run_case

    root = Path(__file__).resolve().parent.parent / "corpus" / "sql" / case
    for event in to_events(run_case(load_case(root)), event_time="2026-01-01T00:00:00Z"):
        assert not _errors(RUN_EVENT, event)
        for dataset in event["outputs"]:
            assert not _errors(COLUMN_LINEAGE_FACET, dataset["facets"]["columnLineage"])
