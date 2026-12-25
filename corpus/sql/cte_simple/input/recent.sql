WITH recent AS (
  SELECT o.order_id, o.customer_id, o.amount
  FROM sales.orders AS o
  WHERE o.order_date >= DATE '2024-01-01'
)
SELECT r.customer_id, SUM(r.amount) AS recent_amount
FROM recent AS r
GROUP BY r.customer_id;
