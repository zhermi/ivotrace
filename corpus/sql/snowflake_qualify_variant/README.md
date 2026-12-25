# Snowflake qualify variant

Dialect: snowflake.

Snowflake `QUALIFY` (a filter on a window) and semi-structured access `col:path::type`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
