"""Every corpus case must produce exactly its expected lineage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ivotrace.corpus import compare, discover_cases, project, run_case

CORPUS = Path(__file__).resolve().parent.parent / "corpus"
CASES = discover_cases(CORPUS)


def test_corpus_is_large_enough() -> None:
    assert len(CASES) >= 25


@pytest.mark.parametrize("case", CASES, ids=[f"{c.language}/{c.name}" for c in CASES])
def test_case(case) -> None:  # type: ignore[no-untyped-def]
    assert case.expected_path.exists(), (
        f"missing {case.expected_path}; generate it with scripts/update_corpus.py and review it"
    )
    expected = json.loads(case.expected_path.read_text(encoding="utf-8"))
    problems = compare(expected, project(run_case(case)))
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("case", CASES, ids=[f"{c.language}/{c.name}" for c in CASES])
def test_case_is_documented(case) -> None:  # type: ignore[no-untyped-def]
    readme = case.path / "README.md"
    assert readme.exists()
    assert len(readme.read_text(encoding="utf-8").strip().splitlines()) >= 3
