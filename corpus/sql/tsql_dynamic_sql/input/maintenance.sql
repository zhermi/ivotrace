DECLARE @table sysname = N'dbo.Sales';
DECLARE @sql nvarchar(max) = N'SELECT * FROM ' + @table;
EXEC (@sql);
EXEC sp_executesql @sql;
EXEC dbo.usp_refresh_marts;
GO
CREATE PROCEDURE dbo.usp_load AS
BEGIN
  INSERT INTO dbo.Target (Id) SELECT Id FROM dbo.Source;
END
GO
INSERT INTO dbo.Audit (Id) SELECT s.Id FROM dbo.Source AS s;
