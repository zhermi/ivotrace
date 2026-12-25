CREATE TABLE dw.customer_stats AS
SELECT o.customer_id,
       COUNT(*) AS order_count,
       COUNT(DISTINCT o.product_id) AS product_count,
       SUM(o.amount) AS total_amount,
       AVG(o.amount) AS avg_amount,
       MAX(o.order_date) AS last_order
FROM sales.orders AS o
GROUP BY o.customer_id;
