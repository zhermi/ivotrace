# Server

> **Experimental.** The server is under construction. Today it manages
> projects through a REST API; it cannot run scans yet, and it has **no
> authentication**, so it is meant for one person on their own machine. The
> design is recorded in [ADR 0008](adr/0008-server-stack.md).

## Install and start

```sh
pip install "ivotrace[server]"             # SQLite, nothing else to install
pip install "ivotrace[server,postgres]"    # to use PostgreSQL
ivotrace serve
```

`ivotrace serve` creates the instance directory if needed, applies the
database migrations, and listens on `http://127.0.0.1:8000`. The interactive
API documentation is at `http://127.0.0.1:8000/docs`. Stop the server with
Ctrl+C. The options are described in [CLI.md](CLI.md#ivotrace-serve).

## Instance directory

One directory holds everything an instance needs:

| File | Content |
| --- | --- |
| `ivotrace.db` | The SQLite database (when no `database_url` is set). |
| `config.toml` | Optional configuration file (see below). |
| `instance.lock` | Lock that allows only one server per directory. |

The directory is `--data-dir`, else `$IVOTRACE_DATA_DIR`, else `~/.ivotrace`.
On Linux and macOS it is created readable by its owner only. A second server
on the same directory refuses to start; the lock is freed when the server
stops, even after a crash.

## Configuration

Each setting comes from, in this order: the command option, the environment
variable, `config.toml` in the instance directory, the default.

| Setting | Option | Variable | Default |
| --- | --- | --- | --- |
| `data_dir` | `--data-dir` | `IVOTRACE_DATA_DIR` | `~/.ivotrace` (cannot be set in `config.toml`) |
| `database_url` | | `IVOTRACE_DATABASE_URL` | SQLite file `ivotrace.db` in the instance directory |
| `host` | `--host` | `IVOTRACE_HOST` | `127.0.0.1` |
| `port` | `--port` | `IVOTRACE_PORT` | `8000` |
| `unsafe_no_auth` | `--unsafe-no-auth` | `IVOTRACE_UNSAFE_NO_AUTH` | `false` |
| `scan_workers` | | `IVOTRACE_SCAN_WORKERS` | `2` scans at the same time |
| `scan_timeout` | | `IVOTRACE_SCAN_TIMEOUT` | `1800` seconds |
| `scan_memory_limit` | | `IVOTRACE_SCAN_MEMORY_LIMIT` | `2GiB` |
| `max_upload_size` | | `IVOTRACE_MAX_UPLOAD_SIZE` | `200MiB` per archive |
| `max_extracted_size` | | `IVOTRACE_MAX_EXTRACTED_SIZE` | `2GiB` of files per archive |
| `max_file_size` | | `IVOTRACE_MAX_FILE_SIZE` | `20MiB` per file |
| `max_archive_files` | | `IVOTRACE_MAX_ARCHIVE_FILES` | `50000` files per archive |
| `max_compression_ratio` | | `IVOTRACE_MAX_COMPRESSION_RATIO` | `100` (extracted size / compressed size of a file) |

Sizes are numbers of bytes or strings with a unit: `MiB` and `GiB` are powers
of 1024, `MB` and `GB` powers of 1000. The scan and archive limits apply to
uploaded archives and server scans, which are being developed: they have no
effect yet.

Example `config.toml`:

```toml
port = 8100
database_url = "postgresql+psycopg://ivotrace@db.example:5432/ivotrace"
```

Unknown keys and invalid values stop the server with a message that names
them. Prefer `IVOTRACE_DATABASE_URL` for a URL that contains a password: it
then stays out of files. IvoTrace masks the password whenever it prints the
URL.

## Network

Until accounts and roles exist, the server only accepts a local address
(`127.0.0.1`, `::1`, `localhost`). Any other `host` is refused, because
anyone who could reach the server could read and change every project.
`--unsafe-no-auth` (or `unsafe_no_auth = true`) accepts the risk and prints a
warning; use it only on a trusted, isolated network, for example inside a
container that is not published.

## Database and migrations

SQLite needs no setup. For PostgreSQL, create an empty database and a user
that owns it, install the `postgres` extra and set `database_url`.

The schema is created and upgraded by migrations shipped with IvoTrace.
`ivotrace serve` applies the pending ones at startup; `ivotrace db upgrade`
applies them without starting the server. Migrations cannot be undone: back
up the database before upgrading IvoTrace. A database upgraded by a newer
IvoTrace is refused by an older one.

## REST API

- Everything is under `/api/v1`. The contract is
  [`openapi.json`](openapi.json); `/docs` shows it in the browser.
- `GET /api/v1/health` answers while the process runs; `GET /api/v1/ready`
  also checks the database and its schema (`503` otherwise). Neither needs
  authentication, now or later.
- Projects: `GET` and `POST /api/v1/projects`, `GET`, `PATCH` and `DELETE
  /api/v1/projects/{id}`. Deleting a project deletes its sources, scans and
  lineage graphs.
- Ids of projects, sources and scans are random UUIDs.

Every error has the same format, with a stable `code` that clients can test.
For example, creating a second project named `warehouse` returns `409`:

```json
{
  "error": {
    "code": "PROJECT_NAME_TAKEN",
    "message": "a project named 'warehouse' already exists",
    "details": {"name": "warehouse"}
  }
}
```

Invalid requests return `422` with the code `VALIDATION_ERROR` and the list
of problems in `details.errors` (each with its `location`, `message` and
`type`); the submitted values are never echoed.

Lists are paginated: `limit` (1 to 500, default 50) and `cursor`. A page is
`{"items": [...], "next_cursor": "..."}`; pass `next_cursor` as `cursor` to
get the next page, until it is `null`.
