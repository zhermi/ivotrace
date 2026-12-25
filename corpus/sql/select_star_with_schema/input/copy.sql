CREATE TABLE crm.customers_copy AS
SELECT * FROM crm.customers;

SELECT c.*, o.amount
FROM crm.customers AS c
JOIN sales.orders AS o ON o.customer_id = c.id;
