# Derived tables

Dialect: ansi.

Nested subqueries in `FROM` are flattened: `total_with_vat` traces back to `sales.orders.amount` with kind `aggregate`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json` (no difference in the edges).
