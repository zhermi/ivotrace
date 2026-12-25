# Oracle PL/SQL control flow

Dialect: oracle.

Static SQL inside `IF`/`ELSE`, a cursor `FOR` loop and an exception handler of an anonymous block. The
statements are analyzed wherever they appear (lineage is what the code can do); the conditions, the
loop and the handler are not, which the `PROCEDURAL_BLOCK` entry (lines 1-17) states.

- `DELETE FROM mart.weekly_sales` (line 3) carries no column lineage.
- `UPDATE mart.weekly_sales w SET w.refreshed = 'N'` (line 5) writes a constant: no source column.
- The cursor query of the `FOR` loop (line 7) feeds the record `r`: `PLSQL_VARIABLE`. The `INSERT` that
  reads `r.store_id` (line 8) is skipped too (`PLSQL_VARIABLE`): `R` must not become a table.
- `INSERT INTO mart.weekly_sales` (lines 10-11): `STORE_ID` is copied (`direct`) from `SALES.ORDERS`, and is
  the `GROUP BY` key (`filter`); `REVENUE` aggregates `AMOUNT` (`aggregate`).
- `audit_pkg.update(...)` (line 12) is a procedure call, not an `UPDATE` statement: nothing is reported.
- The `INSERT INTO ops.errors` of the exception handler (line 15) writes constants from `DUAL`: no source
  column.

Reviewed on 2026-12-25: the maintainer walked through every edge and coverage entry against this
description.
