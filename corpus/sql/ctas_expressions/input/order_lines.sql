CREATE TABLE dw.order_lines AS
SELECT l.order_id,
       l.quantity * l.unit_price AS gross_amount,
       CAST(l.discount_pct AS DECIMAL(5, 2)) / 100 AS discount_rate,
       UPPER(TRIM(l.sku)) AS sku,
       'EUR' AS currency
FROM sales.order_lines AS l;
