INSERT INTO dw.customer_dim
SELECT c.id, c.name, c.country_code
FROM crm.customers AS c;

INSERT INTO dw.unknown_target
SELECT c.id, c.name
FROM crm.customers AS c;
