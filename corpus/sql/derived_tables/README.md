# Derived tables

Dialect: ansi.

Nested subqueries in `FROM` are flattened: `total_with_vat` traces back to `sales.orders.amount` with kind `aggregate`.
