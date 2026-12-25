SELECT t.account_id,
       t.booked_at,
       SUM(t.amount) OVER (PARTITION BY t.account_id ORDER BY t.booked_at
                           ROWS UNBOUNDED PRECEDING) AS running_balance,
       ROW_NUMBER() OVER (PARTITION BY t.account_id ORDER BY t.booked_at DESC) AS recency_rank,
       LAG(t.amount) OVER (PARTITION BY t.account_id ORDER BY t.booked_at) AS previous_amount
FROM core.transactions AS t;
