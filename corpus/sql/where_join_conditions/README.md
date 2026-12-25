# Where join conditions

Dialect: ansi.

Comma joins: the join conditions are written in `WHERE`.

- `o.customer_id = c.customer_id` and `c.agent_id = a.agent_id` compare columns of two relations of
  the query: all four columns are `join` edges to the result.
- `a.region = 'EMEA'` and `o.amount > 100` keep or drop rows: `filter` edges.
- The `EXISTS` subquery is a filter, including its correlation `r.order_id = o.order_id`: it compares
  a column of the subquery with a column of the outer query, so `sales.returns.order_id` and
  `sales.orders.order_id` are `filter` edges, not `join` edges.
- `order_id` and `customer_name` are copied (`direct`) from `sales.orders.order_id` and
  `crm.customers.name`.
