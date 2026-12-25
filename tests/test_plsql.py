from __future__ import annotations

from ivotrace.parsers.sql.plsql import extract_block_statements
from ivotrace.parsers.sql.splitter import RawStatement, split_statements


def _block(text: str, dialect: str = "oracle") -> RawStatement:
    statements = split_statements(text, dialect)
    assert statements[0].procedural
    return statements[0]


def test_static_statements_keep_their_text_and_position() -> None:
    text = "\n\nBEGIN\n  DELETE FROM a.t;\n  INSERT INTO a.u (x)\n  SELECT y FROM a.v;\nEND;\n/\n"
    contents = extract_block_statements(_block(text), "oracle")
    assert contents is not None
    assert [s.text for s in contents.statements] == [
        "DELETE FROM a.t",
        "INSERT INTO a.u (x)\n  SELECT y FROM a.v",
    ]
    assert [(s.start_line, s.end_line) for s in contents.statements] == [(4, 4), (5, 6)]
    first = contents.statements[0]
    assert text[first.start : first.start + len(first.text)] == first.text
    assert contents.variable_uses == []


def test_declared_variables_and_loop_records_are_never_columns() -> None:
    text = (
        "DECLARE\n"
        "  v_id NUMBER := 1;\n"
        "  CURSOR c_rows IS SELECT id FROM a.s;\n"
        "BEGIN\n"
        "  UPDATE a.t SET a.t.flag = 'Y' WHERE id = v_id;\n"
        "  FOR r IN c_rows LOOP INSERT INTO a.u (id) VALUES (r.id); END LOOP;\n"
        "  INSERT INTO a.w (v_id) SELECT s.v_id FROM a.s s;\n"
        "END;\n"
    )
    contents = extract_block_statements(_block(text), "oracle")
    assert contents is not None
    assert [(u.line, u.names) for u in contents.variable_uses] == [
        (3, ()),  # the cursor query feeds the loop record
        (5, ("V_ID",)),
        (6, ("R",)),
        (7, ("V_ID",)),  # a column named like a variable is ambiguous in PL/SQL: skipped
    ]
    assert contents.statements == []


def test_queries_feeding_variables_are_reported() -> None:
    text = (
        "DECLARE n NUMBER; BEGIN\n"
        "SELECT COUNT(*) INTO n FROM a.t;\n"
        "FOR r IN (SELECT id FROM a.s) LOOP NULL; END LOOP;\n"
        "END;"
    )
    contents = extract_block_statements(_block(text), "oracle")
    assert contents is not None
    assert [(u.line, u.kind) for u in contents.variable_uses] == [(2, "query"), (3, "query")]


def test_procedure_calls_named_like_statements_are_not_statements() -> None:
    contents = extract_block_statements(_block("BEGIN audit_pkg.update('x'); END;"), "oracle")
    assert contents is not None
    assert contents.statements == []
    assert contents.variable_uses == []


def test_blocks_that_cannot_be_examined_safely_are_left_whole() -> None:
    nested_subprogram = (
        "DECLARE PROCEDURE log_it IS BEGIN NULL; END; BEGIN DELETE FROM a.t; log_it; END;"
    )
    nested_declare = "BEGIN DECLARE x NUMBER; BEGIN DELETE FROM a.t; END; END;"
    routine = "CREATE OR REPLACE PROCEDURE p AS BEGIN DELETE FROM a.t; END;"
    for text in (nested_subprogram, nested_declare, routine):
        assert extract_block_statements(_block(text), "oracle") is None
    assert extract_block_statements(_block("BEGIN DELETE FROM t; END", "tsql"), "tsql") is None
