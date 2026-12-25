from __future__ import annotations

import json
import re
from html.parser import HTMLParser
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


# Attributes whose value the browser loads or navigates to.
_URL_ATTRIBUTES = frozenset(
    {"src", "href", "srcset", "action", "formaction", "data", "poster", "background"}
    | {"xlink:href", "ping", "manifest", "imagesrcset"}
)
# An absolute or protocol-relative URL: "https://", "//", "ftp://"...
_REMOTE = re.compile(r"^\s*(?:[a-z][a-z0-9+.-]*:)?//", re.IGNORECASE)
# Script and style code that reaches the network.
_NETWORK_CODE = re.compile(
    r"""\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts)\b"""
    r"""|\bimport\s*\(|@import"""
    r"""|url\(\s*['"]?\s*(?:[a-z][a-z0-9+.-]*:)?//"""
    r"""|\.(?:src|href)\s*=\s*['"`]\s*(?:[a-z][a-z0-9+.-]*:)?//"""
    r"""|setAttribute(?:NS)?\([^)]*['"](?:src|href|xlink:href)['"]\s*,\s*['"`]\s*(?:[a-z][a-z0-9+.-]*:)?//""",
    re.IGNORECASE,
)


class _ExternalResourceFinder(HTMLParser):
    """Collect everything in an HTML page that would load a resource from the network.

    The JSON data block is not executed, so analyzed code embedded in it (SQL with
    URLs in comments, for example) is not reported.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []
        self._in_code = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        for name, value in values.items():
            candidates = value.split(",") if name.endswith("srcset") else [value]
            remote_url = name in _URL_ATTRIBUTES and any(_REMOTE.match(c) for c in candidates)
            is_code = name == "style" or name.startswith("on")
            if remote_url or (is_code and _NETWORK_CODE.search(value)):
                self.found.append(f"<{tag} {name}={value!r}>")
        if tag == "meta" and values.get("http-equiv", "").lower() == "refresh":
            self.found.append(f"<meta http-equiv=refresh content={values.get('content')!r}>")
        self._in_code = tag == "style" or (
            tag == "script" and values.get("type", "") != "application/json"
        )

    def handle_endtag(self, tag: str) -> None:
        self._in_code = False

    def handle_data(self, data: str) -> None:
        if self._in_code:
            self.found.extend(m.group(0) for m in _NETWORK_CODE.finditer(data))


def _external_resources(html: str) -> list[str]:
    finder = _ExternalResourceFinder()
    finder.feed(html)
    finder.close()
    return finder.found


def test_html_is_self_contained(warehouse_graph: ProvenanceGraph) -> None:
    html = render_html(warehouse_graph)
    assert _external_resources(html) == []
    match = re.search(
        r'<script id="ivotrace-data" type="application/json">(.*?)</script>', html, re.S
    )
    assert match is not None
    payload = json.loads(match.group(1))
    assert payload["summary"]["statements"] == 5
    assert len(payload["graph"]["datasets"]) == len(warehouse_graph.datasets)


@pytest.mark.parametrize(
    "injected",
    [
        '<script src="https://cdn.example.com/lib.js"></script>',
        '<link rel="stylesheet" href="//fonts.example.com/font.css">',
        '<img srcset="local.png 1x, https://img.example.com/big.png 2x">',
        "<style>@import url('https://cdn.example.com/theme.css');</style>",
        '<div style="background: url(https://img.example.com/bg.png)"></div>',
        "<script>fetch('/api/lineage');</script>",
        "<script>import('https://cdn.example.com/module.js');</script>",
        "<script>document.body.appendChild(new Image()).src = 'https://t.example.com/p.gif';</script>",
        '<meta http-equiv="refresh" content="0; url=https://example.com/">',
    ],
)
def test_html_offline_check_detects_external_resources(
    warehouse_graph: ProvenanceGraph, injected: str
) -> None:
    # Guards the guard: adding a CDN or any remote resource to the report must fail the test above.
    html = render_html(warehouse_graph).replace("</head>", injected + "\n</head>", 1)
    assert _external_resources(html) != []


def test_html_offline_check_ignores_urls_in_analyzed_code(tmp_path: Path) -> None:
    sql = "-- see https://wiki.example.com/fetch(x)\nSELECT 'https://example.com' AS url FROM t;\n"
    html = render_html(scan(write(tmp_path / "u", {"u.sql": sql}), ScanOptions()))
    assert "https://example.com" in html
    assert _external_resources(html) == []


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
