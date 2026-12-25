SELECT e.emp_id,
       e.manager_id,
       LEVEL AS depth,
       SYS_CONNECT_BY_PATH(e.last_name, '/') AS chain
FROM hr.employees e
START WITH e.manager_id IS NULL
CONNECT BY PRIOR e.emp_id = e.manager_id;
