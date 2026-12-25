# Tsql update from join

Dialect: tsql.

T-SQL `UPDATE alias ... FROM ... JOIN`, `TOP` with `ORDER BY`, and statements without semicolons.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
