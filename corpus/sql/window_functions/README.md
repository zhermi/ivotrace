# Window functions

Dialect: ansi.

Window functions: arguments, `PARTITION BY` and `ORDER BY` columns all give `aggregate` edges (the value depends on several rows).

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
