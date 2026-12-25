"""Share of corpus cases whose lineage matches ``expected.json``, per dialect.

Usage::

    uv run python scripts/coverage_score.py            # table
    uv run python scripts/coverage_score.py --json     # machine-readable
    uv run python scripts/coverage_score.py --badge out.json  # shields.io endpoint badge

Exit code 1 when a case fails, so the script can gate CI.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from ivotrace.corpus import compare, discover_cases, project, run_case

ROOT = Path(__file__).resolve().parent.parent / "corpus"


def score() -> dict[str, dict[str, object]]:
    results: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for case in discover_cases(ROOT):
        expected = json.loads(case.expected_path.read_text(encoding="utf-8"))
        try:
            ok = not compare(expected, project(run_case(case)))
        except Exception:  # a crash is a failed case, not a crashed score
            ok = False
        results[f"{case.language}/{case.label}"].append((case.name, ok))
    table: dict[str, dict[str, object]] = {}
    for key in sorted(results):
        cases = results[key]
        passed = sum(ok for _, ok in cases)
        table[key] = {
            "passed": passed,
            "total": len(cases),
            "percent": round(100 * passed / len(cases), 1),
            "failed": [name for name, ok in cases if not ok],
        }
    return table


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--badge", type=Path, help="write a shields.io endpoint JSON file")
    args = parser.parse_args()
    table = score()
    passed = sum(int(str(v["passed"])) for v in table.values())
    total = sum(int(str(v["total"])) for v in table.values())
    overall = round(100 * passed / total, 1) if total else 0.0
    if args.json:
        print(
            json.dumps(
                {"overall": overall, "passed": passed, "total": total, "dialects": table}, indent=2
            )
        )
    else:
        print(f"{'language/dialect':<20} {'cases':>7} {'score':>8}")
        for key, row in table.items():
            print(f"{key:<20} {row['passed']:>3}/{row['total']:<3} {row['percent']:>7}%")
            for name in row["failed"]:  # type: ignore[attr-defined]
                print(f"    failing: {name}")
        print(f"{'overall':<20} {passed:>3}/{total:<3} {overall:>7}%")
    if args.badge:
        color = "brightgreen" if overall == 100 else "yellow" if overall >= 80 else "red"
        badge = {"schemaVersion": 1, "label": "corpus", "message": f"{overall}%", "color": color}
        args.badge.write_text(json.dumps(badge) + "\n", encoding="utf-8")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
