"""Reproducible JSON serialization of the provenance graph."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from ivotrace.graph.fragment import GraphFragment, canonicalize
from ivotrace.graph.model import FORMAT_VERSION, ProvenanceGraph


class GraphFormatError(ValueError):
    """Raised when a file is not a valid IvoTrace provenance graph."""


def _canonical(graph: ProvenanceGraph) -> ProvenanceGraph:
    graph = graph.model_copy(deep=True)
    fragment = GraphFragment(graph.datasets, graph.transformations, graph.edges, graph.coverage)
    canonicalize(fragment)
    graph.metadata.files.sort(key=lambda f: f.path)
    return graph


def dumps(graph: ProvenanceGraph) -> str:
    """Serialize ``graph`` to canonical JSON.

    Keys and lists are sorted, the encoding is UTF-8 without escaping and lines
    end with ``\\n``: two analyses of the same code give byte-identical output.
    """
    data = _canonical(graph).model_dump(mode="json")
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def loads(text: str) -> ProvenanceGraph:
    """Parse and validate a graph serialized by :func:`dumps`."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GraphFormatError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or "format_version" not in data:
        raise GraphFormatError(
            "not an IvoTrace provenance graph (missing 'format_version'); "
            "create one with 'ivotrace scan <path> --output lineage.json'"
        )
    version = data["format_version"]
    if version != FORMAT_VERSION:
        raise GraphFormatError(
            f"unsupported format_version {version!r}; this IvoTrace reads version {FORMAT_VERSION}"
        )
    try:
        return ProvenanceGraph.model_validate(data)
    except ValidationError as exc:
        raise GraphFormatError(f"invalid provenance graph: {exc}") from exc


def write_graph(graph: ProvenanceGraph, path: Path) -> None:
    """Write ``graph`` to ``path`` as canonical JSON (UTF-8, LF line endings)."""
    path.write_bytes(dumps(graph).encode("utf-8"))


def read_graph(path: Path) -> ProvenanceGraph:
    """Read a graph written by :func:`write_graph`."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GraphFormatError(f"cannot read {path}: {exc.strerror or exc}") from exc
    try:
        return loads(text)
    except GraphFormatError as exc:
        raise GraphFormatError(f"{path}: {exc}") from exc
