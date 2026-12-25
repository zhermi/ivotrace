CREATE VIEW stg.v_orders AS
SELECT o.order_id, o.amount, CAST(o.ordered_at AS DATE) AS order_date
FROM raw.orders AS o;
