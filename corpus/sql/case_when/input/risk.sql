SELECT a.account_id,
       CASE
         WHEN a.balance < 0 THEN 'overdrawn'
         WHEN a.balance > a.credit_limit THEN 'over limit'
         ELSE a.status
       END AS risk_status,
       COALESCE(a.nickname, a.iban) AS label
FROM core.accounts AS a;
