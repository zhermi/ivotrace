# Bigquery unnest struct

Dialect: bigquery.

BigQuery backquoted names, `UNNEST` (a table function whose columns come from its argument) and nested struct fields.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json`. The only difference: the reviewer read `o.customer.address.city` as a copy
(`direct`); the maintainer kept `transform`, because a field is extracted from the struct value. Coverage entries point to the line of the construct.
