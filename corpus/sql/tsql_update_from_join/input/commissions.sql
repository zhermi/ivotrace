UPDATE s
SET s.Commission = s.Amount * r.Rate
FROM dbo.Sales AS s
INNER JOIN dbo.CommissionRates AS r ON r.RegionId = s.RegionId
WHERE s.Commission IS NULL;

SELECT TOP 5 c.Name, c.Revenue
FROM dbo.Customers AS c
ORDER BY c.Revenue DESC;

SELECT a.Id, a.Total INTO #totals FROM dbo.Accounts AS a
INSERT INTO dbo.AccountTotals (Id, Total) SELECT t.Id, t.Total FROM #totals AS t
