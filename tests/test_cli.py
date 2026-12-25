from __future__ import annotations

import json
from pathlib import Path

import pytest

from ivotrace import __version__
from ivotrace.cli import EXIT_ANALYSIS, EXIT_OK, EXIT_USAGE, main

from .conftest import ROOT

DOCS = ROOT / "docs"


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_command_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys)
    assert code == EXIT_USAGE
    assert "scan" in err


def test_invalid_argument_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["impact", "x.json"])  # --table or --column is required
    assert exc.value.code == EXIT_USAGE


def test_scan_writes_json_and_html(
    capsys: pytest.CaptureFixture[str], warehouse: Path, tmp_path: Path
) -> None:
    out_json, out_html = tmp_path / "out" / "lineage.json", tmp_path / "out" / "lineage.html"
    code, _, err = run(capsys, "scan", str(warehouse), "-o", str(out_json), "-o", str(out_html))
    assert code == EXIT_OK
    assert "Scanned 3 file(s)" in err
    assert json.loads(out_json.read_text(encoding="utf-8"))["format_version"] == 1
    assert out_html.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_scan_without_output_prints_json(
    capsys: pytest.CaptureFixture[str], warehouse: Path
) -> None:
    code, out, _ = run(capsys, "scan", str(warehouse), "--quiet")
    assert code == EXIT_OK
    assert json.loads(out)["metadata"]["files"][0]["path"] == "a_ddl.sql"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["scan", "does-not-exist"], "path not found"),
        (["scan", ".", "--dialect", "klingon"], "unknown SQL dialect"),
        (["scan", ".", "-o", "out.txt"], "use a .json or .html extension"),
        (["scan", ".", "--schema", "missing.yaml"], "schema catalog not found"),
        (["coverage", "missing.json"], "lineage file not found"),
    ],
)
def test_usage_errors(capsys: pytest.CaptureFixture[str], args: list[str], message: str) -> None:
    code, _, err = run(capsys, *args)
    assert code == EXIT_USAGE
    assert message in err


def test_empty_folder_is_usage_error(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, _, err = run(capsys, "scan", str(tmp_path))
    assert code == EXIT_USAGE
    assert "no SQL file found" in err


def test_invalid_lineage_is_analysis_error(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    code, _, err = run(capsys, "coverage", str(bad))
    assert code == EXIT_ANALYSIS
    assert "format_version" in err


def test_invalid_catalog_is_analysis_error(
    capsys: pytest.CaptureFixture[str], warehouse: Path, tmp_path: Path
) -> None:
    catalog = tmp_path / "schema.yaml"
    catalog.write_text("tables: [1, 2]\n", encoding="utf-8")
    code, _, err = run(capsys, "scan", str(warehouse), "--schema", str(catalog), "-q")
    assert code == EXIT_ANALYSIS
    assert "'tables' must map" in err


def test_fail_on_warning(
    capsys: pytest.CaptureFixture[str], warehouse: Path, tmp_path: Path
) -> None:
    out = tmp_path / "l.json"
    code, _, _ = run(capsys, "scan", str(warehouse), "-o", str(out), "--fail-on", "warning", "-q")
    assert code == EXIT_ANALYSIS
    code, _, _ = run(capsys, "scan", str(warehouse), "-o", str(out), "--fail-on", "error", "-q")
    assert code == EXIT_OK


@pytest.fixture
def lineage(capsys: pytest.CaptureFixture[str], warehouse: Path, tmp_path: Path) -> Path:
    out = tmp_path / "lineage.json"
    assert main(["scan", str(warehouse), "-o", str(out), "-q"]) == EXIT_OK
    capsys.readouterr()
    return out


def test_impact_downstream_text(capsys: pytest.CaptureFixture[str], lineage: Path) -> None:
    code, out, _ = run(capsys, "impact", str(lineage), "--column", "raw.orders.amount")
    assert code == EXIT_OK
    assert "raw.orders.amount affects:" in out
    assert "mart.revenue (table)" in out
    assert "per_customer" not in out  # intermediate CTE hidden by default


def test_impact_upstream_json(capsys: pytest.CaptureFixture[str], lineage: Path) -> None:
    code, out, _ = run(
        capsys,
        "impact",
        str(lineage),
        "--column",
        "mart.revenue.revenue",
        "--direction",
        "upstream",
        "--format",
        "json",
    )
    assert code == EXIT_OK
    data = json.loads(out)
    reached = {(n["dataset_name"], n["column"], n["category"]) for n in data["nodes"]}
    assert ("raw.orders", "amount", "value") in reached
    assert ("raw.orders", "status", "control") in reached
    nodes = {(n["dataset_name"], n["column"]): n for n in data["nodes"]}
    amount = nodes[("raw.orders", "amount")]
    assert amount["edge_kinds"] == ["direct"]  # raw.orders.amount -> stg.paid.amount
    assert amount["path_kinds"] == ["aggregate", "direct"]


def test_impact_examples_in_the_docs_are_real(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    lineage = tmp_path / "lineage.json"
    assert main(["scan", str(DOCS / "examples" / "impact"), "-o", str(lineage), "-q"]) == EXIT_OK
    docs = (DOCS / "CLI.md").read_text(encoding="utf-8")
    for args in (
        ["--column", "sales.orders.amount"],
        ["--column", "mart.customer_value.net", "--direction", "upstream"],
    ):
        code, out, _ = run(capsys, "impact", str(lineage), *args)
        assert code == EXIT_OK
        assert f"$ ivotrace impact lineage.json {' '.join(args)}\n{out}" in docs


def test_impact_table_and_depth(capsys: pytest.CaptureFixture[str], lineage: Path) -> None:
    code, out, _ = run(capsys, "impact", str(lineage), "--table", "raw.orders", "--depth", "1")
    assert code == EXIT_OK
    assert "stg.paid" in out
    assert "mart.revenue" not in out


def test_impact_unknown_column_suggests(capsys: pytest.CaptureFixture[str], lineage: Path) -> None:
    code, _, err = run(capsys, "impact", str(lineage), "--column", "raw.orders.nope")
    assert code == EXIT_USAGE
    assert "known columns: amount" in err
    code, _, err = run(capsys, "impact", str(lineage), "--table", "orderz")
    assert code == EXIT_USAGE
    assert "not found" in err


def test_coverage_text_and_json(capsys: pytest.CaptureFixture[str], lineage: Path) -> None:
    code, out, _ = run(capsys, "coverage", str(lineage))
    assert code == EXIT_OK
    assert "SELECT_STAR_UNRESOLVED" in out
    assert "c_mart.sql:7" in out
    code, out, _ = run(capsys, "coverage", str(lineage), "--format", "json")
    data = json.loads(out)
    assert data["summary"]["partial"] == 1
    assert data["summary"]["statements"] == 5


def test_export_formats(capsys: pytest.CaptureFixture[str], lineage: Path, tmp_path: Path) -> None:
    events = tmp_path / "events.json"
    code, _, _ = run(
        capsys,
        "export",
        str(lineage),
        "--format",
        "openlineage",
        "-o",
        str(events),
        "--dataset-namespace",
        "ansi=postgres://db:5432",
    )
    assert code == EXIT_OK
    payload = json.loads(events.read_text(encoding="utf-8"))
    assert {e["eventType"] for e in payload} == {"COMPLETE"}
    assert any(o["namespace"] == "postgres://db:5432" for e in payload for o in e["outputs"])

    lines = tmp_path / "events.jsonl"
    assert main(["export", str(lineage), "--format", "openlineage", "-o", str(lines), "-q"]) == 0
    assert len(lines.read_text(encoding="utf-8").splitlines()) == len(payload)

    copy = tmp_path / "copy.json"
    assert main(["export", str(lineage), "--format", "json", "-o", str(copy), "-q"]) == 0
    assert copy.read_bytes() == lineage.read_bytes()

    html = tmp_path / "report.html"
    assert main(["export", str(lineage), "--format", "html", "-o", str(html), "-q"]) == 0
    assert "ivotrace-data" in html.read_text(encoding="utf-8")


def test_export_bad_namespace(
    capsys: pytest.CaptureFixture[str], lineage: Path, tmp_path: Path
) -> None:
    code, _, err = run(
        capsys,
        "export",
        str(lineage),
        "--format",
        "openlineage",
        "-o",
        str(tmp_path / "e.json"),
        "--dataset-namespace",
        "oops",
    )
    assert code == EXIT_USAGE
    assert "SYSTEM=NAMESPACE" in err
