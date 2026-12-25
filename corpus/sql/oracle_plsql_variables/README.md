# Oracle PL/SQL variables

Dialect: oracle.

An anonymous block with a `DECLARE` section. PL/SQL variables look like columns in SQL, so no lineage
is guessed through them.

- `SELECT ... INTO v_total` (line 6) feeds a variable: `PLSQL_VARIABLE`, no edge.
- `UPDATE gl.periods ... = v_status ... = v_month` (line 7) uses variables: `PLSQL_VARIABLE`, no edge
  (in particular no `PERIODS.V_STATUS` column is invented).
- `INSERT INTO gl.period_totals ... VALUES (v_month, v_total)` (line 8): `PLSQL_VARIABLE`, no edge.
- The static `INSERT INTO gl.ledger_archive ... SELECT` (lines 9-10) uses no variable and is analyzed:
  `ENTRY_ID` and `AMOUNT` are copied (`direct`) from `GL.LEDGER`, whose `ARCHIVED` column filters the
  rows (`filter`).
- The block itself is reported as `PROCEDURAL_BLOCK` (lines 1-12).

Reviewed on 2026-12-25: the maintainer walked through every edge and coverage entry against this
description.
