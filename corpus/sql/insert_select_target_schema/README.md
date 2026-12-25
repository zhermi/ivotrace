# Insert select target schema

Dialect: ansi.

`INSERT` without a column list: mapped through the catalog when the target is known; recorded as `unknown` with a coverage entry otherwise.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
