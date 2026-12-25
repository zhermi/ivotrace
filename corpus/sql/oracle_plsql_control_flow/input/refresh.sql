BEGIN
  IF TO_CHAR(SYSDATE, 'D') = '1' THEN
    DELETE FROM mart.weekly_sales;
  ELSE
    UPDATE mart.weekly_sales w SET w.refreshed = 'N';
  END IF;
  FOR r IN (SELECT s.store_id, s.region FROM ref.stores s) LOOP
    INSERT INTO mart.store_log (store_id) VALUES (r.store_id);
  END LOOP;
  INSERT INTO mart.weekly_sales (store_id, revenue)
  SELECT o.store_id, SUM(o.amount) FROM sales.orders o GROUP BY o.store_id;
  audit_pkg.update('weekly_sales');
EXCEPTION
  WHEN OTHERS THEN
    INSERT INTO ops.errors (job, message) SELECT 'weekly', 'refresh failed' FROM dual;
    RAISE;
END;
/
