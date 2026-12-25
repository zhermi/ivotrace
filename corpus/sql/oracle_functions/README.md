# Oracle functions

Dialect: oracle.

Oracle idioms: `/` separators, `NVL`, `DECODE`, `||`, old outer join `(+)`, `DUAL`, `ROWNUM`, `SYSDATE` and `USER`. The outer join condition `e.dept_id = d.dept_id(+)` is written in `WHERE` but matches rows: both columns are `join` edges to the view.

Reviewed on 2026-12-25: the lineage was derived independently from the SQL and
`docs/GRAPH_FORMAT.md`, without reading `expected.json`, then compared edge by edge with
`expected.json`. The only difference (the `(+)` outer join condition was a `filter`) was fixed
in the engine: it is a `join`.
