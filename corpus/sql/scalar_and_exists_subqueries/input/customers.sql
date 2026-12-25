SELECT c.customer_id,
       (SELECT MAX(o.order_date)
        FROM sales.orders AS o
        WHERE o.customer_id = c.customer_id) AS last_order_date
FROM crm.customers AS c
WHERE EXISTS (SELECT 1
              FROM sales.orders AS o2
              WHERE o2.customer_id = c.customer_id AND o2.amount > 1000)
  AND c.country IN (SELECT country_code FROM ref.eu_countries);
