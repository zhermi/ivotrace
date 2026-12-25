SELECT o.order_id,
       c.name AS customer_name,
       p.label AS product_label,
       s.carrier
FROM sales.orders AS o
INNER JOIN crm.customers AS c ON c.customer_id = o.customer_id
LEFT JOIN catalog.products AS p ON p.product_id = o.product_id
FULL OUTER JOIN logistics.shipments AS s
  ON s.order_id = o.order_id AND s.status = 'SHIPPED';
