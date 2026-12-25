# Cte recursive

Dialect: postgres.

Recursive CTE: lineage of the anchor and recursive members is recorded; the iteration dependency is reported as partial coverage.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges). Coverage entries point to the line of the construct.
