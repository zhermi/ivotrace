WITH RECURSIVE org_chart (employee_id, manager_id, depth) AS (
  SELECT e.employee_id, e.manager_id, 1
  FROM hr.employees AS e
  WHERE e.manager_id IS NULL
  UNION ALL
  SELECT e.employee_id, e.manager_id, oc.depth + 1
  FROM hr.employees AS e
  JOIN org_chart AS oc ON e.manager_id = oc.employee_id
)
SELECT employee_id, depth FROM org_chart;
