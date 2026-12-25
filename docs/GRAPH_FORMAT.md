# Provenance graph format (version 1)

`ivotrace scan` writes the provenance graph as a JSON file, usually named
`lineage.json`. This document is the reference of that format. The JSON Schema
generated from the code is [`graph-format.schema.json`](graph-format.schema.json).

The format is designed to be:

- **Reproducible.** Analyzing the same code twice gives byte-identical files,
  so lineage can be committed and reviewed in Git diffs.
- **Honest.** What could not be analyzed is recorded as `unknown` edges and
  coverage entries, with the file and line to look at.
- **Mergeable.** Graphs from several files and several parsers combine into one.

## Top level

```json
{
  "format_version": 1,
  "metadata": { ... },
  "datasets": [ ... ],
  "transformations": [ ... ],
  "edges": [ ... ],
  "coverage": [ ... ]
}
```

| Field | Type | Description |
| --- | --- | --- |
| `format_version` | `1` | Version of this format. Readers must reject versions they do not know. |
| `metadata` | object | How and from what the graph was produced. |
| `datasets` | array | Tables, views, files, temporary tables, CTEs and query results, with their columns. |
| `transformations` | array | The statements that read and write datasets. |
| `edges` | array | How each column is derived, column by column. |
| `coverage` | array | What could not be analyzed, or only partially. |

## Metadata

```json
{
  "generator": "ivotrace",
  "ivotrace_version": "0.1.0",
  "generated_at": null,
  "source_commit": "3f2a9c1e...",
  "source_dirty": false,
  "dialect": "oracle",
  "catalog_sha256": null,
  "files": [
    {
      "path": "views/orders.sql",
      "sha256": "9b1d...",
      "size": 1834,
      "parser": "sql",
      "dialect": "oracle",
      "encoding": "utf-8",
      "statements": 12
    }
  ]
}
```

| Field | Description |
| --- | --- |
| `generated_at` | ISO 8601 UTC time. `null` by default, because a timestamp would make two analyses differ. Set from `SOURCE_DATE_EPOCH` when that variable is defined, or from the clock with `ivotrace scan --timestamp`. |
| `source_commit`, `source_dirty` | Git commit of the scanned folder and whether it had uncommitted changes; `null` outside a Git repository. |
| `dialect` | Dialect used, when all files share one. |
| `catalog_sha256` | SHA-256 of the `--schema` file, if one was used. |
| `files[].path` | Path relative to the scanned folder, always with `/` separators. |
| `files[].sha256`, `size` | Hash and size of the file **as stored on disk**, before decoding. |
| `files[].encoding` | Encoding used to read it (`utf-8`, `cp1252` or `latin-1`). |
| `files[].statements` | Number of statements found; the basis of the coverage percentage. |

## Datasets

```json
{
  "id": "oracle://SALES.ORDERS",
  "name": "SALES.ORDERS",
  "kind": "table",
  "system": "oracle",
  "origin": "referenced",
  "columns": [
    {"id": "oracle://SALES.ORDERS#AMOUNT", "name": "AMOUNT", "data_type": "NUMBER(12,2)", "ordinal": 3}
  ],
  "defined_by": []
}
```

| Field | Description |
| --- | --- |
| `id` | Stable identifier, see [Identifiers](#identifiers). |
| `name` | Qualified name as resolved by the database (normalized case). |
| `kind` | `table`, `view`, `file`, `temp` (temporary table), `cte`, `query` (result of a `SELECT` that writes nothing) or `external`. |
| `system` | Namespace of the dataset, by default the dialect (`oracle`, `tsql`...). |
| `origin` | `defined` (created by the analyzed code), `catalog` (described by the `--schema` file) or `referenced` (only read or written; its definition is elsewhere). |
| `columns` | Columns known for this dataset. Only columns that the code uses, or that a definition or the catalog declares, are listed. |
| `columns[].ordinal` | 0-based position when the column order is known (definitions and catalog), otherwise `null`. |
| `defined_by` | Ids of the transformations that create the dataset. |

### The wildcard column `*`

A column named `*` stands for "columns of this dataset that are not known
statically". It appears when `SELECT *` cannot be expanded or a column
reference is ambiguous. Edges from or to `*` are always of kind `unknown`, and
come with a coverage entry. IvoTrace never invents column names.

## Transformations

```json
{
  "id": "tx_5d2c0a9e8f1b3c47",
  "parser": "sql",
  "statement_kind": "insert_select",
  "targets": ["oracle://DWH.FACT_SALES"],
  "sources": ["oracle://SALES.ORDERS", "oracle://SALES.CUSTOMERS"],
  "source_location": {"file": "load/fact_sales.sql", "start_line": 12, "end_line": 30, "statement_index": 3},
  "sql": "INSERT INTO dwh.fact_sales (...)\nSELECT ..."
}
```

| Field | Description |
| --- | --- |
| `statement_kind` | `select`, `create_table`, `create_table_as`, `create_view`, `insert_select`, `insert_values`, `select_into`, `update`, `merge`, `delete`, or a parser-specific value. |
| `targets` | Datasets written. CTEs are not listed: they are internal to the statement. |
| `sources` | Datasets read from outside the statement. |
| `source_location` | File, first and last line (1-based, inclusive) and 0-based index of the statement in its file. |
| `sql` | The statement, normalized (pretty-printed) by the parser. |

Statements that carry no lineage (`GRANT`, `DROP`...) and statements that fail
to parse produce no transformation, only coverage entries.

## Edges

```json
{
  "source": "oracle://SALES.ORDERS#AMOUNT",
  "target": "oracle://DWH.FACT_SALES#TOTAL",
  "target_type": "column",
  "kind": "aggregate",
  "expression": "SUM(o.amount)",
  "transformation_id": "tx_5d2c0a9e8f1b3c47"
}
```

| Field | Description |
| --- | --- |
| `source` | Id of a column. |
| `target` | Id of a column, or of a dataset when `target_type` is `dataset`. |
| `target_type` | `column` for value lineage, `dataset` for control lineage. |
| `kind` | How the source contributes, see below. |
| `expression` | SQL of the derivation (value edges) or of the condition (control edges). |
| `transformation_id` | The statement that creates this dependency. |

### Edge kinds

**Value lineage** (the source flows into the target value, `target_type: column`):

| Kind | Meaning | Example |
| --- | --- | --- |
| `direct` | Copied as is, possibly renamed. | `SELECT o.amount AS total` |
| `transform` | Computed from the source, row by row. | `o.amount * fx.rate`, `CASE`, `CAST`, `COALESCE`, a lookup through a scalar subquery |
| `aggregate` | Computed from several rows. | `SUM(o.amount)`, `ROW_NUMBER() OVER (PARTITION BY ...)` (window arguments, `PARTITION BY` and `ORDER BY` columns), Oracle `SYS_CONNECT_BY_PATH` |

**Control lineage** (the source decides which rows exist or match, not their
values; `target_type: dataset`):

| Kind | Meaning | Example |
| --- | --- | --- |
| `filter` | Decides which rows exist. | `WHERE` (except join conditions), `HAVING`, `QUALIFY`, `GROUP BY` keys, `ORDER BY` with `LIMIT`/`TOP`, conditions of `EXISTS`/`IN` subqueries, `CONNECT BY` |
| `join` | Decides how rows are matched. | columns of `JOIN ... ON` and `USING`, `MERGE ... ON`; in `WHERE`, an equality between qualified columns of two relations of the same query (comma joins, `UPDATE ... FROM`, `DELETE ... USING`) and conditions with Oracle's `(+)` |

A control edge targets the whole dataset because it affects every column of
it. This keeps the graph small (one edge instead of one per output column) and
matches OpenLineage's dataset-level indirect lineage. Impact analysis
propagates it to all columns of the dataset.

**Uncertainty:**

| Kind | Meaning |
| --- | --- |
| `unknown` | A dependency may exist but could not be proven: unresolved `*`, ambiguous column, unknown target columns. Always paired with a coverage entry. |

Derived tables (subqueries in `FROM`) are flattened: an edge goes straight from
the physical source to the column that reads the subquery, its kind is the
strongest kind along the way (`aggregate` > `transform` > `direct`) and its
expression shows the inner expression. CTEs, in contrast, are datasets of
their own (`kind: cte`), so each hop through a CTE is a separate edge.

## Coverage entries

```json
{
  "code": "SELECT_STAR_UNRESOLVED",
  "severity": "warning",
  "message": "'*' cannot be expanded: the columns of legacy.orders are unknown. Provide them with --schema (or a CREATE TABLE in the analyzed code).",
  "location": {"file": "report.sql", "start_line": 4, "end_line": 4, "statement_index": 1},
  "transformation_id": "tx_...",
  "parser": "sql"
}
```

| Severity | Meaning |
| --- | --- |
| `info` | Nothing was lost: the statement carries no lineage, or something was handled in a way worth knowing (encoding fallback, table function). |
| `warning` | Lineage is partial: some derivations are `unknown`, approximated or missing. |
| `error` | The element could not be analyzed at all. |

Codes of the SQL parser:

| Code | Severity | Meaning |
| --- | --- | --- |
| `PARSE_ERROR` | error | The statement is not valid in the chosen dialect. |
| `ANALYSIS_FAILED` | error | The statement parsed, but its analysis failed (a bug: please report it). |
| `PARSER_CRASHED` | error | A parser plugin failed on a whole file. |
| `SELECT_STAR_UNRESOLVED` | warning | `*` over a dataset whose columns are unknown. |
| `COLUMN_AMBIGUOUS` | warning | An unqualified column could come from several tables. |
| `COLUMN_NOT_FOUND` | warning | A column is provided by no table in scope. |
| `COLUMN_NOT_IN_SCHEMA` | warning | A qualified column is missing from the known columns of its table. |
| `UNRESOLVED_QUALIFIER` | warning | `x.col` where `x` is not a table or alias in scope. |
| `COLUMN_ALIAS_UNRESOLVED` | warning | `FROM t AS x(a, b)` over a table of unknown columns. |
| `INSERT_TARGET_COLUMNS_UNKNOWN` | warning | `INSERT` without column list into a table of unknown columns. |
| `COLUMN_COUNT_MISMATCH` | warning | Different column counts between a target and its query, or `UNION` branches. |
| `RECURSIVE_CTE_PARTIAL` | warning | Recursive CTE: the dependency of each iteration on the previous one is not represented. |
| `HIERARCHICAL_QUERY_PARTIAL` | warning | Oracle `CONNECT BY`: `LEVEL` and path values are not modeled. |
| `UNSUPPORTED_CONSTRUCT` | warning | A construct inside a statement is not supported (e.g. `PIVOT`). |
| `UNSUPPORTED_STATEMENT` | warning | A whole statement is not supported. |
| `DYNAMIC_SQL` | warning | `EXECUTE IMMEDIATE`, `EXEC (@sql)`, `sp_executesql`: SQL built at run time. |
| `PROCEDURE_CALL` | warning | A stored procedure is called; its body is not analyzed. |
| `PROCEDURAL_BLOCK` | warning | PL/SQL or T-SQL procedural code. The static `INSERT`, `UPDATE`, `DELETE` and `MERGE` statements of Oracle anonymous blocks are analyzed; control flow, variables, routines (`CREATE PROCEDURE`, packages, triggers) and T-SQL blocks are not yet. |
| `PLSQL_VARIABLE` | warning | A statement of a PL/SQL block uses variables or a loop record, or a query feeds them (`SELECT ... INTO`, cursors): it is skipped, because a variable would look like a column. |
| `TABLE_FUNCTION` | info | `UNNEST`, `FLATTEN`...: columns derived from the function arguments. |
| `DUPLICATE_COLUMN_NAME` | info | A query returns two columns with the same name; their lineage is merged. |
| `STATEMENT_IGNORED` | info | The statement carries no column lineage (`GRANT`, `DROP`, `SET`...). |
| `ENCODING_FALLBACK` | info | The file is not valid UTF-8 and was decoded as Windows-1252 or Latin-1. |
| `SCHEMA_CONFLICT` | info | Two sources disagree on the type of a column. |

Plugins may define their own codes; they should be `UPPER_SNAKE_CASE`.

### Coverage percentage

`ivotrace coverage` classifies each statement:

- **complete**: no warning or error,
- **partial**: at least one warning,
- **failed**: at least one error,
- **ignored**: only `STATEMENT_IGNORED` (no lineage to find).

The percentage is `complete / (statements - ignored)`.

## Identifiers

All identifiers are deterministic: they depend only on the analyzed code, never
on time, order of files or memory addresses.

| Element | Form | Example |
| --- | --- | --- |
| Dataset | `<system>://<qualified name>` | `postgres://sales.orders` |
| Temporary table (T-SQL `#name`) | `<system>://temp/<file>/<name>` | `tsql://temp/load.sql/#staging` |
| CTE | `<system>://<transformation id>/cte/<name>` | `ansi://tx_5d2c0a9e8f1b3c47/cte/paid` |
| Query result | `<system>://<transformation id>/query` | `ansi://tx_5d2c0a9e8f1b3c47/query` |
| Column | `<dataset id>#<column name>` | `postgres://sales.orders#amount` |
| Transformation | `tx_` + 16 hex digits of SHA-256(file path, statement text with collapsed whitespace, occurrence) | `tx_5d2c0a9e8f1b3c47` |

- Names are normalized the way the database resolves them: upper case for
  Oracle and Snowflake, lower case for PostgreSQL, DuckDB, T-SQL and ANSI.
  Quoted identifiers keep their case, except in case-insensitive dialects
  (T-SQL, DuckDB), where `[Orders]` and `orders` are the same table.
  BigQuery table names are case-sensitive, its column names are not.
- Unqualified table names stay unqualified unless a default schema is given
  (`--default-schema`, or `default_schema` in the catalog). Use the same
  convention across files so that they chain.
- T-SQL `#temp` tables are session-local, so their id includes the file.
- Moving a statement within its file keeps its transformation id; editing it,
  or moving it to another file, changes it. Identical statements in one file
  are told apart by their occurrence number.
- Readers must not parse ids: use `columns[]` to find the dataset of a column.

## Canonical order

To keep files stable in Git:

- object keys are sorted, the encoding is UTF-8, lines end with `\n`, and the
  file ends with a newline;
- `datasets` are sorted by `id`; their `columns` by `ordinal` (known first),
  then by `name`;
- `transformations` by file, start line, then `id`; their `targets` and
  `sources` alphabetically;
- `edges` by `target`, `source`, `kind`, `transformation_id`, `expression`;
- `coverage` by file, start line, end line, `code`, `message`;
- `metadata.files` by `path`.

## Merging

Graphs produced from several files, or by several parsers, merge by identity:

- datasets with the same `id` become one; their columns are united; `kind`,
  `name` and `origin` come from the strongest origin (`defined` > `catalog` >
  `referenced`); a type conflict adds a `SCHEMA_CONFLICT` entry;
- transformations, edges and coverage entries that are identical are kept once.

Across files, the scanner repeats the analysis until the datasets defined by
the files stop changing (at most 6 passes). A view created in `a.sql` is
therefore resolved in `b.sql` whatever the order of the files.

## Versioning

- `format_version` changes for incompatible changes: a field removed, renamed
  or whose meaning changes.
- New coverage codes, edge expressions and statement kinds may appear within
  version 1; consumers should accept codes they do not know.
- The JSON Schema is strict (`additionalProperties: false`), and IvoTrace
  refuses files with another `format_version`, with an actionable message.
- Regenerate the schema after any model change with
  `uv run python scripts/gen_schema.py`; the test suite fails if it is outdated.
