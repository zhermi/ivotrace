# Non lineage and encoding

Dialect: postgres.

Statements without lineage (`SET`, `GRANT`, `DROP`, `CREATE INDEX`, `TRUNCATE`, `COMMENT`) are counted as ignored; a Windows-1252 file is decoded and reported.
