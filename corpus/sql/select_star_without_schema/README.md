# Select star without schema

Dialect: ansi.

`SELECT *` on a table of unknown columns: an `unknown` edge between wildcard columns and a coverage warning, never invented columns.
