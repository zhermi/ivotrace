SELECT order_id, name, amount
FROM sales.orders AS o
JOIN crm.customers AS c ON c.customer_id = o.customer_id;
