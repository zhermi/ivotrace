SELECT o.region, SUM(o.amount) AS total
FROM sales.orders AS o
WHERE o.status = 'PAID'
  AND o.order_date >= DATE '2024-01-01'
GROUP BY o.region
HAVING COUNT(*) > 10;
