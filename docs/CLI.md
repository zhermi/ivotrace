# Command-line reference

```
ivotrace scan      analyze SQL files and build the lineage graph
ivotrace impact    what a table or column affects, or depends on
ivotrace export    convert a lineage graph to OpenLineage, HTML or JSON
ivotrace coverage  report what could not be analyzed
ivotrace --version
```

Every command accepts `-q/--quiet` (errors only) and `-v/--verbose`
(progress details). Messages go to stderr; results go to stdout or to the
`--output` file. Nothing is sent over the network.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success. |
| `1` | Usage error: invalid arguments, unknown path, table or column. The message says what to change. |
| `2` | Analysis error: invalid lineage or catalog file, unreadable sources, or the `--fail-on` threshold of `scan` was reached. |

## `ivotrace scan`

```sh
ivotrace scan <path> [--dialect DIALECT] [--schema FILE] [-o FILE]...
```

Analyzes a file, or a folder recursively (`.git`, `.venv`, `node_modules`
and similar folders are skipped). Files are matched by parser: the SQL parser
reads `*.sql`, `*.ddl` and `*.dml`.

| Option | Description |
| --- | --- |
| `--dialect` | `ansi` (default), `postgres`, `oracle`, `tsql`, `duckdb`, `snowflake`, `bigquery`. Other sqlglot dialects are accepted on a best-effort basis. |
| `--schema FILE` | Schema catalog, YAML or JSON (see below). Resolves `SELECT *`, unqualified columns and `INSERT` without column list. |
| `-o, --output FILE` | Write the graph to `FILE`. The extension chooses the format: `.json` (the [graph format](GRAPH_FORMAT.md)) or `.html` (interactive report). Repeatable. Without it, the JSON goes to stdout. |
| `--include GLOB` | Only analyze files whose relative path or name matches. Repeatable. |
| `--exclude GLOB` | Skip matching files. Repeatable. |
| `--namespace NAME` | System part of dataset ids (default: the dialect). Use the same value for code that targets the same database. |
| `--default-schema NAME` | Schema of unqualified table names, so that `orders` and `sales.orders` are the same table. |
| `--encoding NAME` | Force the encoding of source files. By default UTF-8 is tried, then Windows-1252, then Latin-1, and fallbacks are reported in the coverage. |
| `--timestamp` | Record the current time in the metadata. By default the output is byte-for-byte reproducible and has no timestamp (set `SOURCE_DATE_EPOCH` for a reproducible one). |
| `--fail-on {never,error,warning}` | Exit with code 2 if the coverage has entries of that severity or worse. Useful in CI. |

```console
$ ivotrace scan warehouse/ -o lineage.json -o lineage.html
Scanned 2 file(s), 7 statement(s): 9 datasets, 33 edges. Coverage 85.7% (1 warning(s), 0 error(s)).
Wrote lineage.json
Wrote lineage.html
Run 'ivotrace coverage <lineage.json>' for details on what was not analyzed.
```

### Schema catalog

```yaml
default_schema: sales          # optional: schema of unqualified names
tables:
  sales.orders:                # qualified name, as written in SQL
    columns:
      - order_id: integer      # name: type
      - customer_id: integer
      - amount                 # a name alone is fine
  sales.customers: [customer_id, name, country]
  sales.products: {product_id: integer, label: text}
```

Column order matters for `INSERT` without a column list. Names are normalized
like the SQL that reads them (upper case for Oracle, lower case for
PostgreSQL...). The catalog takes precedence over `CREATE TABLE` statements
found in the code, which are used as a catalog as well.

### The HTML report

The `.html` output is a single file with no external resource: it opens
offline, from a file share or an email attachment.

- Click a column to light up its full chain, upstream and downstream. The
  side panel lists its provenance trail by depth, marking columns that only
  decide rows (`rows`), and shows each derivation with its SQL and `file:line`.
- Click a table header for its columns and the statements that write and read it.
- Press `/` to search a table or column, `Esc` to clear the selection. Drag to
  pan, scroll to zoom.
- The URL keeps the selection (`report.html#<column id>`), so a link points to
  a column.
- The **Coverage** tab lists every entry with its location.

## `ivotrace impact`

```sh
ivotrace impact <lineage.json> (--table T | --column T.C) [--direction downstream|upstream] [--depth N] [--format text|json] [--all]
```

| Option | Description |
| --- | --- |
| `--table T` | Start from every column of a table: qualified name (`sales.orders`), unique short name (`orders`) or dataset id. Case-insensitive. |
| `--column T.C` | Start from one column (`sales.orders.amount`) or a column id. |
| `--direction` | `downstream` (default): what this affects. `upstream`: what this depends on. |
| `--depth N` | Maximum number of hops. |
| `--format` | `text` (default) or `json`. |
| `--all` | Also list intermediate nodes (CTEs, query results). |

Each reached column has a depth (number of hops) and a category from the best
path:

- `value`: only value edges, so the values themselves flow;
- `control`: through at least one `filter` or `join` edge, so the rows are
  affected, not necessarily the values;
- `unknown`: through an `unknown` edge, so the dependency is possible but not proven.

```console
$ ivotrace impact lineage.json --column raw.orders.amount
raw.orders.amount affects:
  stg.orders_eur (view)
    amount_eur                     depth 1  value    [transform]
  mart.customer_revenue (table)
    country_rank                   depth 3  value    [aggregate]
    revenue_eur                    depth 3  value    [aggregate]
  report.country_kpi (table)
    revenue_eur                    depth 4  value    [aggregate]
```

```console
$ ivotrace impact lineage.json --column report.country_kpi.revenue_eur --direction upstream --depth 2
report.country_kpi.revenue_eur depends on:
  mart.customer_revenue (table)
    country                        depth 1  control  [filter]
    revenue_eur                    depth 1  value    [aggregate]
  raw.customers (table)
    country                        depth 2  control  [direct,filter]
    customer_id                    depth 2  control  [filter,join]
    name                           depth 2  control  [filter]
```

## `ivotrace export`

```sh
ivotrace export <lineage.json> --format openlineage|html|json -o <file>
```

| Option | Description |
| --- | --- |
| `--format openlineage` | One OpenLineage `RunEvent` (`eventType: COMPLETE`) per transformation, with the `schema` and `columnLineage` dataset facets and the `sql` job facet. CTEs are collapsed into the lineage from physical inputs to outputs. A `.jsonl` or `.ndjson` output writes one event per line; otherwise a JSON array. |
| `--format html` | The interactive report. |
| `--format json` | The graph in canonical form. |
| `--dataset-namespace SYSTEM=NS` | OpenLineage namespace of a system, e.g. `oracle=oracle://db.example:1521`. Repeatable. Default: the system name. |
| `--job-namespace NS` | OpenLineage job namespace (default `ivotrace`). Jobs are named `<file>#<transformation id>`. |
| `--producer URI` | OpenLineage producer (default `urn:ivotrace:<version>`). |
| `--event-time TIME` | `eventTime` of the events (default: `metadata.generated_at`, else now). |

Edge kinds map to OpenLineage transformations as `direct` → `DIRECT/IDENTITY`,
`transform` → `DIRECT/TRANSFORMATION`, `aggregate` → `DIRECT/AGGREGATION`,
`filter` → `INDIRECT/FILTER`, `join` → `INDIRECT/JOIN`, `unknown` →
`INDIRECT/UNKNOWN`. Control edges go to the dataset-level `dataset` list of the
`columnLineage` facet.

The file can be sent to any OpenLineage backend (Marquez, DataHub,
OpenMetadata...) with their own tools; IvoTrace itself never sends anything.

## `ivotrace coverage`

```sh
ivotrace coverage <lineage.json> [--format text|json] [--min-severity info|warning|error]
```

```console
$ ivotrace coverage lineage.json
Coverage: 85.7% of analyzable statements fully analyzed
  files: 2  statements: 7  complete: 6  partial: 1  failed: 0  ignored: 0

WARNING (1)
  02_marts.sql:18  WARNING  SELECT_STAR_UNRESOLVED  '*' cannot be expanded: the columns of legacy.unknown_table are unknown. Provide them with --schema (or a CREATE TABLE in the analyzed code).
```

The JSON format has a `summary` object and the list of `entries`. The codes
are listed in [GRAPH_FORMAT.md](GRAPH_FORMAT.md#coverage-entries).
