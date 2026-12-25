"""The parser example of docs/WRITING_A_PARSER.md must keep working."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from ivotrace.parsers import Parser
from ivotrace.parsers.sql import SqlParser
from ivotrace.scanner import scan

from .conftest import write

EXAMPLE = Path(__file__).resolve().parent.parent / "docs" / "examples" / "mapping_parser.py"


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("mapping_parser", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.MappingParser


def test_example_parser(tmp_path: Path) -> None:
    parser = _load()()
    assert isinstance(parser, Parser)
    folder = write(
        tmp_path / "m",
        {
            "rules.mapping.csv": (
                "source_table,source_column,target_table,target_column,rule\n"
                "crm.customers,id,dw.customer_dim,customer_key,\n"
                "crm.customers,first_name,dw.customer_dim,full_name,"
                "first_name || ' ' || last_name\n"
                "crm.customers,,dw.customer_dim,country,\n"
            ),
            "load.sql": "INSERT INTO report.c (k) SELECT customer_key FROM dw.customer_dim;",
        },
    )
    graph = scan(folder, parsers={"mapping-csv": parser, "sql": SqlParser()})
    kinds = {(e.source, e.target, e.kind.value) for e in graph.edges}
    assert (
        "mapping://crm.customers#id",
        "mapping://dw.customer_dim#customer_key",
        "direct",
    ) in kinds
    assert [(c.code, c.location.start_line) for c in graph.coverage if c.location] == [
        ("MAPPING_ROW_INCOMPLETE", 4)
    ]
    assert {f.parser for f in graph.metadata.files} == {"mapping-csv", "sql"}
