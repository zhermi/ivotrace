from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ivotrace import scanner as scanner_module
from ivotrace.graph.serialize import dumps
from ivotrace.parsers.base import ParseContext, ParseResult
from ivotrace.parsers.sql import SqlParser
from ivotrace.resolve.catalog import CatalogError, load_catalog_file
from ivotrace.scanner import ScanError, ScanOptions, decode, discover, scan

from .conftest import CORPUS_SQL, write


def test_two_scans_are_byte_identical(warehouse: Path) -> None:
    assert dumps(scan(warehouse)) == dumps(scan(warehouse))


def test_multi_file_scan_is_byte_identical() -> None:
    first = dumps(scan(CORPUS_SQL / "multi_file_view_chain" / "input"))
    second = dumps(scan(CORPUS_SQL / "multi_file_view_chain" / "input"))
    assert first == second


def test_scan_does_not_depend_on_hash_seed() -> None:
    # Set iteration order changes with PYTHONHASHSEED: compare separate processes.
    outputs = []
    for seed in ("0", "6", "9"):  # 6 and 9 used to expose an unstable message
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-m", "ivotrace", "scan", str(CORPUS_SQL), "--quiet"],
            env=env,
            capture_output=True,
            check=True,
        )
        outputs.append(done.stdout)
    assert outputs[0] == outputs[1] == outputs[2]


def test_metadata_hashes_and_reproducible_timestamp(
    warehouse: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = scan(warehouse)
    assert graph.metadata.generated_at is None
    assert [f.path for f in graph.metadata.files] == ["a_ddl.sql", "b_views.sql", "c_mart.sql"]
    assert all(len(f.sha256) == 64 for f in graph.metadata.files)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    assert scan(warehouse).metadata.generated_at == "2026-01-01T00:00:00Z"
    monkeypatch.delenv("SOURCE_DATE_EPOCH")
    assert scan(warehouse, ScanOptions(timestamp=True)).metadata.generated_at is not None


def test_chaining_does_not_depend_on_file_order(tmp_path: Path) -> None:
    a = write(
        tmp_path / "a",
        {"1.sql": "CREATE VIEW v AS SELECT x, y FROM t;", "2.sql": "SELECT * FROM v;"},
    )
    b = write(
        tmp_path / "b",
        {"2.sql": "CREATE VIEW v AS SELECT x, y FROM t;", "1.sql": "SELECT * FROM v;"},
    )
    for folder in (a, b):
        graph = scan(folder)
        assert not graph.coverage
        query = next(d for d in graph.datasets if d.kind.value == "query")
        assert [c.name for c in query.columns] == ["x", "y"]


def test_include_exclude(tmp_path: Path) -> None:
    folder = write(
        tmp_path / "w",
        {"a.sql": "SELECT 1;", "sub/b.sql": "SELECT 2;", "c.txt": "x", "skip/d.sql": "SELECT 3;"},
    )
    parsers = {"sql": SqlParser()}
    _, files = discover(folder, parsers)
    assert [p.relative_to(folder).as_posix() for p, _ in files] == [
        "a.sql",
        "skip/d.sql",
        "sub/b.sql",
    ]
    _, files = discover(folder, parsers, exclude=["skip/*"])
    assert len(files) == 2
    _, files = discover(folder, parsers, include=["sub/*"])
    assert [p.name for p, _ in files] == ["b.sql"]
    with pytest.raises(ScanError, match="path not found"):
        discover(folder / "nope", parsers)
    with pytest.raises(ScanError, match=r"no parser handles c\.txt"):
        discover(folder / "c.txt", parsers)


def test_decode_fallbacks() -> None:
    assert decode("é\r\n".encode()) == ("é\n", "utf-8", None)
    assert decode(b"\xef\xbb\xbfSELECT 1")[0] == "SELECT 1"
    text, encoding, note = decode("Données".encode("cp1252"))
    assert (text, encoding) == ("Données", "cp1252")
    assert note is not None
    assert decode(b"\x81\x8d")[1] == "latin-1"
    assert decode("é".encode("latin-1"), "latin-1") == ("é", "latin-1", None)


def test_crashing_parser_is_reported(tmp_path: Path) -> None:
    class Broken:
        def __init__(self) -> None:
            self.name = "broken"
            self.file_patterns = ["*.sql"]

        def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
            raise RuntimeError("boom")

    folder = write(tmp_path / "w", {"a.sql": "SELECT 1;"})
    graph = scan(folder, parsers={"broken": Broken()})
    assert [c.code for c in graph.coverage] == ["PARSER_CRASHED"]


def test_catalog_formats(tmp_path: Path) -> None:
    yaml_file = tmp_path / "s.yaml"
    yaml_file.write_text(
        "default_schema: sales\n"
        "tables:\n"
        "  orders:\n"
        "    columns: [{id: int}, amount]\n"
        "  sales.customers: {id: int, name: text}\n",
        encoding="utf-8",
    )
    folder = write(
        tmp_path / "w", {"a.sql": "SELECT * FROM orders o JOIN customers c ON c.id = o.id;"}
    )
    graph = scan(folder, ScanOptions(schema_path=yaml_file))
    query = next(d for d in graph.datasets if d.kind.value == "query")
    assert [c.name for c in query.columns] == ["id", "amount", "name"]
    assert [c.code for c in graph.coverage] == ["DUPLICATE_COLUMN_NAME"]
    ids = {d.id for d in graph.datasets}
    assert {"ansi://sales.orders", "ansi://sales.customers"} <= ids
    assert graph.metadata.catalog_sha256 is not None

    json_file = tmp_path / "s.json"
    json_file.write_text('{"tables": {"t": ["a"]}}', encoding="utf-8")
    assert load_catalog_file(json_file)["tables"] == {"t": ["a"]}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[1]", "top level must be a mapping"),
        ("views: {}", "unknown key"),
        ("tables: {t: 3}", "must have a list or mapping"),
        ("tables: {t: [[1]]}", "single 'name: type' pair"),
        ("tables: {t: [a", "not valid YAML"),
    ],
)
def test_catalog_errors(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "s.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(CatalogError, match=message):
        load_catalog_file(path)


def test_git_is_not_run_when_revision_detection_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Untrusted code may carry a hostile .git/config (core.fsmonitor runs a command).
    (tmp_path / "load.sql").write_text("INSERT INTO t SELECT a FROM s;\n", encoding="utf-8")

    def no_git(root: Path, *args: str) -> str | None:
        raise AssertionError(f"git {' '.join(args)} was run in {root}")

    monkeypatch.setattr(scanner_module, "_git", no_git)
    graph = scan(tmp_path, ScanOptions(detect_git_revision=False))
    assert (graph.metadata.source_commit, graph.metadata.source_dirty) == (None, None)
    assert len(graph.metadata.files) == 1
