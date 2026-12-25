-- Customer contact list.
SELECT c.customer_id AS id,
       c.full_name,
       c.email AS contact_email
FROM crm.customers AS c;
