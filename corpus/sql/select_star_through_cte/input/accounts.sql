WITH active AS (
  SELECT a.id, a.owner, a.balance
  FROM core.accounts AS a
  WHERE a.closed_at IS NULL
)
SELECT *, x.balance * 2 AS doubled
FROM active AS x;

WITH b AS (SELECT branch_id, city FROM core.branches)
SELECT x.*, b.*
FROM (SELECT id, branch_id AS home_branch FROM core.accounts) AS x
JOIN b ON b.branch_id = x.home_branch;
