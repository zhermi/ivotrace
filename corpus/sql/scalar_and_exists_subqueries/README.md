# Scalar and exists subqueries

Dialect: ansi.

Correlated scalar subquery in the projection, `EXISTS` and `IN` subqueries in `WHERE`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json`. The reviewer also proposed `join` edges for the correlation of the scalar
subquery; the format defines no such edge, so the engine is right not to emit one. The `EXISTS`
reads the same columns, so this case does not isolate the correlation of the scalar subquery.
