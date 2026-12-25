# Joins

Dialect: ansi.

INNER, LEFT and FULL joins: every column of the `ON` conditions, including `s.status` in a compound condition, becomes a `join` edge to the result.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
