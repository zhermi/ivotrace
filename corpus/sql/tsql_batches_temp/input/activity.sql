USE SalesDb;
GO
SELECT o.OrderId, o.CustomerId, o.Amount
INTO #recent_orders
FROM [dbo].[Orders] AS o WITH (NOLOCK)
WHERE o.OrderDate >= DATEADD(day, -30, GETDATE());
GO
INSERT INTO dbo.CustomerActivity (CustomerId, RecentAmount)
SELECT r.CustomerId, SUM(r.Amount)
FROM #recent_orders AS r
GROUP BY r.CustomerId
GO
DROP TABLE #recent_orders
GO
