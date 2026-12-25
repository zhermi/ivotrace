# Unqualified ambiguous

Dialect: ansi.

The same query without catalog: each unqualified column is ambiguous, reported and recorded as `unknown` from every candidate.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
