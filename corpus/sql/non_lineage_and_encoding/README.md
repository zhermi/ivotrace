# Non lineage and encoding

Dialect: postgres.

Statements without lineage (`SET`, `GRANT`, `DROP`, `CREATE INDEX`, `TRUNCATE`, `COMMENT`) are counted as ignored; a Windows-1252 file is decoded and reported.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
