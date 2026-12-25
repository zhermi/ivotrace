# 0008. Server stack

- Status: accepted
- Date: 2026-12-25

## Context

After the command-line alpha (0.1), IvoTrace gets a server: a REST API, then
a web interface, accounts and connectors. It is installed by each customer on
their own machines ([ADR 0006](0006-on-premises-without-telemetry.md)), often
by a team that did not choose Python, so installing it must take one command,
and the CLI must stay as light as it is today.

Authentication only arrives a few releases after the first server code. In
the meantime, the server must not become an open door on a network.

## Decision

- **Web framework**: FastAPI served by Uvicorn. The API lives under
  `/api/v1`; its OpenAPI document is generated, kept in `docs/openapi.json`
  and checked in CI, like the graph JSON Schema.
- **Database**: SQLAlchemy 2 with Alembic migrations. **SQLite** by default,
  with no setup; **PostgreSQL** as an option for larger installations. Every
  migration and query must work on both, and the CI runs the database and
  API tests on both.
- **The server is a layer over the core library.** It never reimplements
  parsing or analysis.
- **Optional dependencies.** The server's dependencies are in extras:
  `ivotrace[server]` (FastAPI, Uvicorn, SQLAlchemy, Alembic,
  pydantic-settings) and `ivotrace[postgres]` (the psycopg 3 driver).
  `pip install ivotrace` still installs only the engine and the CLI, and the
  CLI never imports the server's dependencies.
- **psycopg is LGPL-3.0**, an exception to the permissive licenses listed in
  [ADR 0007](0007-mit-license.md). It is accepted because it is the reference
  PostgreSQL driver, IvoTrace only uses it unmodified as a library, and it is
  only installed with the optional `postgres` extra.
- **Instance directory**: one directory holds an instance's database,
  configuration file (`config.toml`) and lock file. It is `~/.ivotrace` by
  default, or `--data-dir`, or `IVOTRACE_DATA_DIR`. Only one server runs per
  instance directory, enforced by an operating-system file lock.
- **Configuration**: command options, then `IVOTRACE_*` environment
  variables, then `config.toml`, then defaults.
- **Migrations**: `ivotrace serve` applies pending migrations at startup and
  logs them; it refuses to start on a database created by a newer IvoTrace.
  `ivotrace db upgrade` runs them separately. Migrations are not reversible:
  going back to an older release means restoring a backup.
- **No network exposure without authentication.** Until accounts exist, the
  server listens on `127.0.0.1`. Any other host is refused unless the
  administrator passes `--unsafe-no-auth`, which prints a warning.
- **Identifiers** of server resources (projects, sources, scans) are random
  UUIDs: they cannot be guessed, and a backup can be restored on another
  instance. Graph nodes keep their deterministic ids
  ([ADR 0003](0003-graph-format-and-deterministic-ids.md)); determinism
  applies to the engine's outputs, not to database rows.
- **API conventions**: one error format
  (`{"error": {"code", "message", "details"}}`) with stable codes, cursor
  pagination on every list, and an access level declared on every route,
  checked by a test.

## Consequences

- One command to try the server (`pip install "ivotrace[server]"`, then
  `ivotrace serve`), and a migration path to PostgreSQL without code changes.
- Supporting two databases costs a CI job and rules out database-specific
  features unless both have them.
- Until authentication is released, the server is meant for one person on
  their own machine; exposing it is an explicit, visible choice.
- Without reversible migrations, upgrades must be preceded by a backup; the
  `backup` and `restore` commands are planned before 1.0.
