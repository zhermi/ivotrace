CREATE TABLE customers (id INTEGER, name VARCHAR, ssn VARCHAR, credit_limit DECIMAL(10, 2));

CREATE VIEW customers_public AS
SELECT * EXCLUDE (ssn) REPLACE (credit_limit / 100 AS credit_limit)
FROM customers;
