CREATE TABLE mart.customer_value AS
WITH paid AS (
  SELECT o.customer_id, o.amount, o.status
  FROM sales.orders o
  WHERE o.status = 'PAID'
)
SELECT c.customer_id,
       SUM(p.amount * (1 - COALESCE(d.rate, 0))) AS net
FROM sales.customers c
LEFT JOIN paid p ON p.customer_id = c.customer_id
LEFT JOIN sales.discounts d ON d.customer_id = c.customer_id
GROUP BY c.customer_id
HAVING SUM(p.amount) > 100;
