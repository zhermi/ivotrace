# Merge upsert

Dialect: oracle.

Oracle `MERGE` with a source subquery, `WHEN MATCHED UPDATE` and `WHEN NOT MATCHED INSERT`; `SYSDATE` is a pseudo-column.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
