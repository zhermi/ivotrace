CREATE VIEW mart.v_revenue AS
SELECT v.order_date, SUM(v.amount) AS revenue
FROM stg.v_orders AS v
GROUP BY v.order_date;
