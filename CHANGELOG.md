# Changelog

All notable changes to IvoTrace are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- SQL: a join condition written in `WHERE` (comma joins, Oracle `(+)`,
  `UPDATE ... FROM`, `DELETE ... USING`) is now a `join` edge instead of a
  `filter` edge. Oracle `SYS_CONNECT_BY_PATH` is now an `aggregate` instead of
  a `transform`, because it reads every ancestor row.

### Added

- Corpus case `where_join_conditions`. The 38 cases released in 0.1.0 have
  all been checked against a lineage derived independently from the SQL.
- Experimental server (`pip install "ivotrace[server]"`, see
  `docs/SERVER.md`): `ivotrace serve` starts a REST API under `/api/v1` with
  health and readiness probes and the management of projects. Its contract is
  `docs/openapi.json`. There is no authentication yet, so the server refuses
  non-local addresses unless `--unsafe-no-auth` is given; it cannot run scans
  yet.
- Server database on SQLite (default) or PostgreSQL (`ivotrace[postgres]`),
  with migrations applied at startup or by `ivotrace db upgrade`, and storage
  of lineage graphs.

## [0.1.0] - 2026-12-25

First public alpha: the SQL engine and the command-line interface.

### Added

- Provenance graph format version 1: datasets, columns, transformations,
  column-level edges (`direct`, `transform`, `aggregate`, `filter`, `join`,
  `unknown`) and coverage entries, with deterministic ids, canonical ordering,
  merging and a generated JSON Schema.
- Parser plugin API with discovery through the `ivotrace.parsers` entry points.
- SQL parser based on sqlglot for ANSI, PostgreSQL, Oracle, T-SQL, DuckDB,
  Snowflake and BigQuery: `SELECT`, `INSERT ... SELECT`, `CREATE TABLE AS`,
  `CREATE VIEW`, `SELECT INTO`, `MERGE`, `UPDATE ... FROM`, `DELETE`; aliases,
  CTEs (recursive ones with partial coverage), subqueries, set operations,
  joins, aggregates, window functions, `CASE`, `SELECT *` with or without a
  schema catalog, ambiguous columns reported in the coverage.
- Statement splitting with T-SQL `GO` batches, Oracle `/` separators, T-SQL
  statements without semicolons, and PL/SQL or T-SQL procedural blocks
  reported as such.
- Static `INSERT`, `UPDATE`, `DELETE` and `MERGE` statements inside Oracle
  anonymous PL/SQL blocks are analyzed. Statements that use PL/SQL variables,
  and queries that feed variables or cursors, are reported (`PLSQL_VARIABLE`)
  instead of being guessed.
- Cross-file lineage: datasets defined in one file are resolved in the others,
  whatever the file order. `CREATE TABLE` statements act as a schema catalog.
- Optional YAML or JSON schema catalog (`--schema`).
- Impact analysis, upstream and downstream, from a table or a column, with
  depth limit, value/control/unknown categories and the edge kinds found on
  the whole path (`path_kinds`), not only on the last hop. The unknown columns
  (`*`) of a table lead to and from its known columns as `unknown`.
- Exports: canonical JSON, OpenLineage `COMPLETE` run events with `schema` and
  `columnLineage` facets, and a self-contained interactive HTML report.
- CLI: `ivotrace scan`, `impact`, `export`, `coverage`, `--version`.
- SQL corpus of 38 cases with expected lineage, and a coverage score script.
