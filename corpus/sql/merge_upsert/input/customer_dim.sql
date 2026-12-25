MERGE INTO dwh.customer_dim t
USING (
  SELECT c.cust_id, c.cust_name, UPPER(c.city) AS city
  FROM stg.customers c
  WHERE c.load_date = TRUNC(SYSDATE)
) s
ON (t.customer_id = s.cust_id)
WHEN MATCHED THEN
  UPDATE SET t.customer_name = s.cust_name, t.city = s.city
WHEN NOT MATCHED THEN
  INSERT (customer_id, customer_name, city)
  VALUES (s.cust_id, s.cust_name, s.city);
