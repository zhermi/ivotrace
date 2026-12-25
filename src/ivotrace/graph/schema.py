"""JSON Schema of the provenance graph, generated from the pydantic models."""

from __future__ import annotations

import json
from typing import Any

from ivotrace.graph.model import ProvenanceGraph

SCHEMA_ID = "https://ivotrace.dev/schemas/graph-format-1.schema.json"


def graph_json_schema() -> dict[str, Any]:
    """Return the JSON Schema (draft 2020-12) of ``lineage.json``."""
    schema = ProvenanceGraph.model_json_schema(mode="serialization")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        **schema,
    }


def graph_json_schema_text() -> str:
    """Return the JSON Schema as canonical text, as stored in ``docs/``."""
    return json.dumps(graph_json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
