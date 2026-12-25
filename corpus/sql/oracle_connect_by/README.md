# Oracle connect by

Dialect: oracle.

Hierarchical query: `START WITH` / `CONNECT BY` columns are filters; `LEVEL` and `SYS_CONNECT_BY_PATH` are reported as partial coverage. `SYS_CONNECT_BY_PATH(e.last_name, '/')` concatenates the names of every ancestor row, so `LAST_NAME` flows into `CHAIN` as an `aggregate`.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json`. The only difference (`SYS_CONNECT_BY_PATH` was a `transform`) was fixed in
the engine: it is an `aggregate`. Coverage entries point to the line of the construct.
