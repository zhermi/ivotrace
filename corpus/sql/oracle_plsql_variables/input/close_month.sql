DECLARE
  v_month   DATE := TRUNC(SYSDATE, 'MM');
  v_status  VARCHAR2(10) := 'CLOSED';
  v_total   NUMBER;
BEGIN
  SELECT SUM(l.amount) INTO v_total FROM gl.ledger l WHERE l.period = v_month;
  UPDATE gl.periods p SET p.status = v_status WHERE p.period_start = v_month;
  INSERT INTO gl.period_totals (period_start, total) VALUES (v_month, v_total);
  INSERT INTO gl.ledger_archive (entry_id, amount)
  SELECT l.entry_id, l.amount FROM gl.ledger l WHERE l.archived = 'Y';
  COMMIT;
END;
/
