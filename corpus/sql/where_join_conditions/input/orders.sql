SELECT o.order_id,
       c.name AS customer_name
FROM sales.orders o, crm.customers c, crm.agents a
WHERE o.customer_id = c.customer_id
  AND c.agent_id = a.agent_id
  AND a.region = 'EMEA'
  AND o.amount > 100
  AND NOT EXISTS (SELECT 1 FROM sales.returns r WHERE r.order_id = o.order_id);
