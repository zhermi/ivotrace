# Cte nested

Dialect: ansi.

CTEs reading CTEs, a `WITH` inside a subquery that reads an outer CTE, and `SELECT *` resolved from CTE columns.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
