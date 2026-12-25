# Group by aggregates

Dialect: ansi.

Aggregate functions give `aggregate` edges; `COUNT(*)` depends on rows only and has no source column.
The `GROUP BY` key `customer_id` is copied (`direct`) and decides which rows exist, one per
customer (`filter` edge to `dw.customer_stats`).

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
