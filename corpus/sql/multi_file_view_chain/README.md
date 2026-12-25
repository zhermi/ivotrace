# Multi file view chain

Dialect: ansi.

A view defined in one file and read in the next: one graph across three files, `SELECT *` resolved from the upstream view.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference). The maintainer also walked through every edge.
