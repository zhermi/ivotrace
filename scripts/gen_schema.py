"""Regenerate ``docs/graph-format.schema.json`` from the pydantic models.

Usage::

    uv run python scripts/gen_schema.py           # write the file
    uv run python scripts/gen_schema.py --check   # exit 1 if it is outdated (CI)
"""

from __future__ import annotations

import sys
from pathlib import Path

from ivotrace.graph.schema import graph_json_schema_text

TARGET = Path(__file__).resolve().parent.parent / "docs" / "graph-format.schema.json"


def main(argv: list[str]) -> int:
    text = graph_json_schema_text()
    if "--check" in argv:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            message = f"{TARGET} is outdated: run 'uv run python scripts/gen_schema.py'"
            print(message, file=sys.stderr)
            return 1
        return 0
    TARGET.write_bytes(text.encode("utf-8"))
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
