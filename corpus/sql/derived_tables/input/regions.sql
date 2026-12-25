SELECT t.region, t.total_amount * 1.2 AS total_with_vat
FROM (
  SELECT r.region, SUM(r.amount) AS total_amount
  FROM (
    SELECT o.amount, s.region
    FROM sales.orders AS o
    JOIN sales.stores AS s ON s.store_id = o.store_id
  ) AS r
  GROUP BY r.region
) AS t;
