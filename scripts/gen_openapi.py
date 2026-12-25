"""Regenerate ``docs/openapi.json``, the contract of the REST API.

Usage::

    uv run python scripts/gen_openapi.py           # write the file
    uv run python scripts/gen_openapi.py --check   # exit 1 if it is outdated (CI)
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from ivotrace.server.app import create_app
from ivotrace.server.settings import load_settings

TARGET = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"


def openapi_text() -> str:
    """The OpenAPI document of the server, as canonical JSON."""
    with tempfile.TemporaryDirectory() as folder:
        # Building the application touches nothing: the instance is opened at startup.
        app = create_app(load_settings(data_dir=Path(folder)))
        document = app.openapi()
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    text = openapi_text()
    if "--check" in argv:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            print(
                f"{TARGET} is outdated: run 'uv run python scripts/gen_openapi.py'", file=sys.stderr
            )
            return 1
        return 0
    TARGET.write_bytes(text.encode("utf-8"))
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
