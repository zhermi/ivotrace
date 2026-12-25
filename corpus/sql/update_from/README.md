# Update from

Dialect: postgres.

PostgreSQL `UPDATE ... SET ... FROM`: value edges for each assignment. In `WHERE`, `r.country = i.country` matches the rows of the source and of the target: `join` edges; `i.status = 'DRAFT'` is a `filter`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json`. The only difference (`r.country = i.country` was a `filter`) was fixed in the
engine: it is a `join`.
