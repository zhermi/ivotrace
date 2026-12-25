# Set operations

Dialect: ansi.

`UNION ALL` and `UNION`: columns are matched by position and named after the first branch.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
