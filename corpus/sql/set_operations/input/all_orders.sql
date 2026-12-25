CREATE VIEW sales.all_orders AS
SELECT order_id, amount, 'web' AS channel FROM web.orders
UNION ALL
SELECT ticket_id, total, 'store' FROM pos.tickets
UNION
SELECT order_id, amount, 'legacy' FROM legacy.orders;
