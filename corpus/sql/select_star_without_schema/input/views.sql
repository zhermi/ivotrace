CREATE VIEW crm.v_customers AS
SELECT * FROM crm.customers;

SELECT v.name FROM crm.v_customers AS v;
