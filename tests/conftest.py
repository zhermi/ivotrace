from __future__ import annotations

from pathlib import Path

import pytest

from ivotrace.graph.model import ProvenanceGraph
from ivotrace.scanner import ScanOptions, scan

ROOT = Path(__file__).resolve().parent.parent
CORPUS_SQL = ROOT / "corpus" / "sql"


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    return folder


WAREHOUSE = {
    "a_ddl.sql": (
        "CREATE TABLE raw.orders (id INT, customer_id INT, amount NUMERIC(10,2), status TEXT);\n"
        "CREATE TABLE raw.customers (id INT, name TEXT, country TEXT);\n"
    ),
    "b_views.sql": ("CREATE VIEW stg.paid AS SELECT * FROM raw.orders WHERE status = 'PAID';\n"),
    "c_mart.sql": (
        "CREATE TABLE mart.revenue AS\n"
        "WITH per_customer AS (\n"
        "  SELECT p.customer_id, SUM(p.amount) AS revenue FROM stg.paid p GROUP BY p.customer_id\n"
        ")\n"
        "SELECT c.name, c.country, pc.revenue\n"
        "FROM per_customer pc JOIN raw.customers c ON c.id = pc.customer_id;\n"
        "SELECT * FROM legacy.unknown;\n"
    ),
}


@pytest.fixture
def warehouse(tmp_path: Path) -> Path:
    return write(tmp_path / "warehouse", WAREHOUSE)


@pytest.fixture
def warehouse_graph(warehouse: Path) -> ProvenanceGraph:
    return scan(warehouse, ScanOptions())
