INSERT INTO dw.daily_sales (sale_date, store_id, amount)
SELECT s.sold_on, s.store, s.total
FROM pos.sales AS s;
