WITH base AS (
  SELECT p.policy_id, p.premium, p.product_code
  FROM ins.policies AS p
),
enriched AS (
  SELECT b.policy_id, b.premium * pr.loading_factor AS loaded_premium
  FROM base AS b
  JOIN ins.products AS pr ON pr.product_code = b.product_code
)
SELECT x.policy_id, x.loaded_premium
FROM (
  WITH ranked AS (SELECT e.policy_id, e.loaded_premium FROM enriched AS e)
  SELECT * FROM ranked
) AS x;
