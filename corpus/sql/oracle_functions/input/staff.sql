CREATE OR REPLACE VIEW hr.v_staff AS
SELECT e.emp_id,
       e.last_name || ', ' || e.first_name AS full_name,
       NVL(d.dept_name, 'UNASSIGNED') AS dept_name,
       DECODE(e.status, 'A', 'Active', 'I', 'Inactive', 'Unknown') AS status_label
FROM hr.employees e, hr.departments d
WHERE e.dept_id = d.dept_id(+)
/
SELECT SYSDATE AS run_date, USER AS run_by FROM DUAL
/
SELECT emp_id FROM hr.employees WHERE ROWNUM <= 10
/
