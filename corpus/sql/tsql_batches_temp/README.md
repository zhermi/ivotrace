# Tsql batches temp

Dialect: tsql.

T-SQL batches separated by `GO`, bracketed names, table hints, `SELECT INTO #temp` and a temp table read in a later batch.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
