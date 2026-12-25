# Insert select column list

Dialect: ansi.

`INSERT INTO ... (columns) SELECT`: values map to the target columns by position, not by name.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
