# Syntax error recovery

Dialect: ansi.

A statement with a syntax error is reported with its line; the statements around it are analyzed.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
