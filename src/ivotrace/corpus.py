"""Shared corpus of code samples with their expected lineage.

Each case lives in ``corpus/<language>/<case>/``::

    input/            source files to scan (synthetic code only)
    expected.json     expected lineage (see :func:`project`)
    case.json         optional: {"dialect": "...", "schema": "schema.yaml", "parser_options": {}}
    schema.yaml       optional schema catalog referenced by case.json
    README.md         what the case checks

``expected.json`` holds a stable *projection* of the graph, not the graph
itself: dataset kinds and columns, edges as ``source -> target [kind]`` lines
and coverage entries as ``CODE file:line`` lines. Expressions, hashes and
versions are left out so that cosmetic changes do not break the corpus.
Transformation ids inside dataset ids (CTEs, query results) are replaced by
the ``file:line`` of the statement.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ivotrace.graph.model import ProvenanceGraph
from ivotrace.scanner import ScanOptions, scan

_TX = re.compile(r"tx_[0-9a-f]{16}")


@dataclass
class CorpusCase:
    """One corpus case."""

    name: str
    path: Path
    dialect: str | None = None
    schema: Path | None = None
    parser_options: dict[str, Any] = field(default_factory=dict)

    @property
    def input_dir(self) -> Path:
        return self.path / "input"

    @property
    def expected_path(self) -> Path:
        return self.path / "expected.json"

    @property
    def language(self) -> str:
        return self.path.parent.name

    @property
    def label(self) -> str:
        return self.dialect or "ansi"


def load_case(path: Path) -> CorpusCase:
    config: dict[str, Any] = {}
    config_path = path / "case.json"
    if config_path.exists():
        config = json.loads(config_path.read_text(encoding="utf-8"))
    schema = config.get("schema")
    return CorpusCase(
        name=path.name,
        path=path,
        dialect=config.get("dialect"),
        schema=path / schema if schema else None,
        parser_options=dict(config.get("parser_options", {})),
    )


def discover_cases(root: Path) -> list[CorpusCase]:
    """All cases under ``root`` (e.g. ``corpus/``), sorted by language then name."""
    return [load_case(p.parent) for p in sorted(root.glob("*/*/input"))]


def run_case(case: CorpusCase) -> ProvenanceGraph:
    options = ScanOptions(
        dialect=case.dialect, schema_path=case.schema, parser_options=case.parser_options
    )
    return scan(case.input_dir, options)


def project(graph: ProvenanceGraph) -> dict[str, Any]:
    """Stable, readable projection of a graph, as stored in ``expected.json``."""
    locations = {
        tx.id: f"{{{tx.source_location.file}:{tx.source_location.start_line}}}"
        for tx in graph.transformations
    }

    def clean(text: str) -> str:
        return _TX.sub(lambda m: locations.get(m.group(0), "{?}"), text)

    datasets = {
        clean(ds.id): {"kind": ds.kind.value, "columns": [c.name for c in ds.columns]}
        for ds in graph.datasets
    }
    edges = sorted(
        {f"{clean(e.source)} -> {clean(e.target)} [{e.kind.value}]" for e in graph.edges}
    )
    coverage = sorted(
        {
            f"{c.code} {c.location.file}:{c.location.start_line}" if c.location else c.code
            for c in graph.coverage
        }
    )
    return {
        "datasets": dict(sorted(datasets.items())),
        "edges": edges,
        "coverage": coverage,
    }


def dumps_projection(projection: dict[str, Any]) -> str:
    return json.dumps(projection, indent=2, ensure_ascii=False) + "\n"


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Human-readable differences between two projections (empty when equal)."""
    problems: list[str] = []
    exp_ds, act_ds = expected.get("datasets", {}), actual.get("datasets", {})
    for ds_id in sorted(set(exp_ds) | set(act_ds)):
        if ds_id not in act_ds:
            problems.append(f"missing dataset {ds_id}")
        elif ds_id not in exp_ds:
            problems.append(f"unexpected dataset {ds_id}")
        elif exp_ds[ds_id] != act_ds[ds_id]:
            problems.append(f"dataset {ds_id}: expected {exp_ds[ds_id]}, got {act_ds[ds_id]}")
    for key in ("edges", "coverage"):
        exp_items, act_items = set(expected.get(key, [])), set(actual.get(key, []))
        problems.extend(
            f"missing {key[:-1] if key == 'edges' else key}: {i}"
            for i in sorted(exp_items - act_items)
        )
        problems.extend(
            f"unexpected {key[:-1] if key == 'edges' else key}: {i}"
            for i in sorted(act_items - exp_items)
        )
    return problems
