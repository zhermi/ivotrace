"""Regenerate ``expected.json`` for corpus cases (after reviewing the change!).

Usage::

    uv run python scripts/update_corpus.py            # every case
    uv run python scripts/update_corpus.py joins merge_upsert

Always review the diff of ``expected.json`` before committing: the corpus is
the reference, the engine is what is being tested.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ivotrace.corpus import discover_cases, dumps_projection, project, run_case

ROOT = Path(__file__).resolve().parent.parent / "corpus"


def main(names: list[str]) -> int:
    cases = discover_cases(ROOT)
    selected = [c for c in cases if not names or c.name in names]
    unknown = set(names) - {c.name for c in cases}
    if unknown:
        print(f"unknown case(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 1
    for case in selected:
        text = dumps_projection(project(run_case(case)))
        previous = (
            case.expected_path.read_text(encoding="utf-8") if case.expected_path.exists() else None
        )
        if previous != text:
            case.expected_path.write_bytes(text.encode("utf-8"))
            print(f"updated {case.language}/{case.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
