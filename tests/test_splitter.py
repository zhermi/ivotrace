from __future__ import annotations

from ivotrace.parsers.sql.splitter import split_statements, split_tsql_without_semicolons


def _texts(sql: str, dialect: str = "ansi") -> list[str]:
    return [s.text for s in split_statements(sql, dialect)]


def test_splits_on_top_level_semicolons_only() -> None:
    sql = "SELECT ';' AS a FROM t; -- c;\nSELECT \"x;y\" FROM u;\n/* ; */"
    assert _texts(sql) == ["SELECT ';' AS a FROM t", 'SELECT "x;y" FROM u']


def test_tracks_lines() -> None:
    sql = "\n\nSELECT a\nFROM t;\n\nSELECT b FROM u"
    stmts = split_statements(sql, "ansi")
    assert [(s.start_line, s.end_line) for s in stmts] == [(3, 4), (6, 6)]
    assert sql[stmts[1].start :].startswith("SELECT b")


def test_tsql_go_batches() -> None:
    sql = "SELECT a FROM t\nGO\nSELECT b FROM u\ngo 2\n"
    stmts = split_statements(sql, "tsql")
    assert [s.text for s in stmts] == ["SELECT a FROM t", "SELECT b FROM u"]
    assert [s.start_line for s in stmts] == [1, 3]


def test_oracle_plsql_block_is_one_procedural_statement() -> None:
    sql = (
        "INSERT INTO t SELECT * FROM s;\n"
        "BEGIN\n  EXECUTE IMMEDIATE 'DROP TABLE x';\n  COMMIT;\nEND;\n/\n"
        "SELECT 1 FROM dual;\n"
    )
    stmts = split_statements(sql, "oracle")
    assert [s.procedural for s in stmts] == [False, True, False]
    assert stmts[1].start_line == 2
    assert stmts[1].end_line == 5
    assert stmts[2].text == "SELECT 1 FROM dual"


def test_oracle_create_procedure_runs_until_slash() -> None:
    sql = (
        "CREATE OR REPLACE PROCEDURE p IS\nBEGIN\n  NULL;\nEND;\n/\n"
        "CREATE VIEW v AS SELECT 1 a FROM dual;"
    )
    stmts = split_statements(sql, "oracle")
    assert [s.procedural for s in stmts] == [True, False]


def test_tsql_begin_end_block_is_kept_together() -> None:
    sql = (
        "IF 1 = 1\nBEGIN\n  INSERT INTO t VALUES (1);\n"
        "  SELECT CASE WHEN a = 1 THEN 1 END FROM t;\nEND;\nSELECT 2;"
    )
    stmts = split_statements(sql, "tsql")
    assert [s.procedural for s in stmts] == [True, False]
    assert stmts[1].text == "SELECT 2"


def test_tsql_begin_transaction_is_not_a_block() -> None:
    assert _texts("BEGIN TRANSACTION; SELECT 1; COMMIT;", "tsql") == [
        "BEGIN TRANSACTION",
        "SELECT 1",
        "COMMIT",
    ]


def test_unterminated_string_keeps_batch_whole() -> None:
    stmts = split_statements("\n  SELECT 'oops FROM t;\nSELECT 1;", "ansi")
    assert len(stmts) == 1
    assert stmts[0].start_line == 2


def test_tsql_without_semicolons() -> None:
    sql = (
        "SELECT a, b INTO #t FROM dbo.x WITH (NOLOCK)\n"
        "INSERT INTO dbo.y (a)\nSELECT a FROM #t UNION ALL SELECT b FROM #t\n"
        "UPDATE dbo.y SET a = 1\n"
        "MERGE INTO dbo.y USING #t s ON s.a = y.a WHEN MATCHED THEN UPDATE SET a = s.a;"
    )
    (stmt,) = split_statements(sql, "tsql")
    pieces = split_tsql_without_semicolons(stmt, "tsql")
    assert [p.text.split()[0] for p in pieces] == ["SELECT", "INSERT", "UPDATE", "MERGE"]
    assert [p.start_line for p in pieces] == [1, 2, 4, 5]
