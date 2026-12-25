BEGIN
  EXECUTE IMMEDIATE 'TRUNCATE TABLE stg.orders';
  INSERT INTO stg.orders SELECT * FROM src.orders;
  COMMIT;
END;
/
INSERT INTO dwh.orders (order_id, amount)
SELECT o.order_id, o.amount FROM stg.orders o;
