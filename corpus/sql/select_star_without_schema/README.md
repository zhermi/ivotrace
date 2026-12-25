# Select star without schema

Dialect: ansi.

`SELECT *` on a table of unknown columns: an `unknown` edge between wildcard columns and a coverage warning, never invented columns.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges). Coverage entries point to the line of the construct.
