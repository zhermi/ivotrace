# Tsql dynamic sql

Dialect: tsql.

Dynamic SQL (`EXEC (@sql)`, `sp_executesql`), procedure calls and a procedure body: reported in the coverage, never guessed. Later statements are still analyzed.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
