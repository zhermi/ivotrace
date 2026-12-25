# Oracle plsql block

Dialect: oracle.

An anonymous PL/SQL block followed by a plain `INSERT`.

- The block is reported as `PROCEDURAL_BLOCK` (its control flow is not analyzed) and its
  `EXECUTE IMMEDIATE` as `DYNAMIC_SQL` (line 2).
- The static `INSERT INTO stg.orders SELECT * FROM src.orders` inside the block (line 3) is analyzed:
  the columns of `src.orders` are unknown, so `SRC.ORDERS.*` feeds `STG.ORDERS.*` through an `unknown`
  edge, with `SELECT_STAR_UNRESOLVED` and `INSERT_TARGET_COLUMNS_UNKNOWN` (line 3). Nothing is mapped
  column by column.
- `COMMIT` carries no lineage.
- After the block, `ORDER_ID` and `AMOUNT` of `DWH.ORDERS` are copied (`direct`) from `STG.ORDERS`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge; the only
difference (the statement inside the block was skipped) was fixed in the engine. The maintainer also
walked through every edge.
