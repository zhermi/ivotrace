# Multi file order independent

Dialect: ansi.

The consumer file is read before the file that defines its source: resolution does not depend on file order. DDL in the code acts as a catalog.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
