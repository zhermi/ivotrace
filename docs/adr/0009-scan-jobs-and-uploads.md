# 0009. Scan jobs and uploaded archives

- Status: accepted
- Date: 2026-12-31

## Context

The server ([ADR 0008](0008-server-stack.md)) stores projects and graphs,
but cannot scan yet. Scans must now run on the server: a user uploads an
archive of code, starts a scan, follows it, then explores its lineage.

Two things make this a trust boundary. The analyzed code is untrusted: a
pathological file may make a parser loop or use all the memory, and that
must never freeze the server. The archives are untrusted too: an archive may
try to write outside its folder (zip slip), claim small sizes and expand to
gigabytes (zip bomb), or contain links and special files.

A scan can take minutes on a large repository, so it cannot run inside an
HTTP request, and the server may stop while scans are running.

## Decision

### Scan jobs

- **The `scans` table is the queue.** `POST /sources/{id}/scans` inserts a
  `queued` scan and returns `202`. A dispatcher thread in the server process
  starts queued scans, oldest first, with at most `scan_workers` running at
  the same time (2 by default). The instance lock already guarantees that a
  single dispatcher exists per database.
- **One new process per scan**, started with the `spawn` method on every
  operating system. The server watches it and can kill it alone, without
  affecting other scans. Starting a process costs about a second, which is
  small compared with a scan. A persistent process pool was rejected: killing
  one job breaks the whole pool, and memory accumulates from one scan to the
  next.
- **Limits.** A scan has a maximum duration (30 minutes by default) and a
  maximum memory (2 GB by default). The time limit is a deadline enforced by
  the server. The memory limit is enforced by watching the resident memory
  of the scan process and its children with `psutil`, every half second, on
  every operating system. A scan over a limit is killed with its children and
  marked `failed`, with the error code `SCAN_TIMEOUT` or
  `SCAN_OUT_OF_MEMORY`.
- **Cancellation**: a queued scan becomes `cancelled` at once; a running scan
  is killed, then becomes `cancelled`. Finished scans cannot be cancelled.
- **No transaction across a scan.** The scan process extracts the archive
  into a temporary folder of the instance directory, calls
  `ivotrace.scanner.scan` and writes the canonical `lineage.json` there. The
  server then reads it and stores it with the graph storage service, in one
  short transaction. The temporary folder is always removed.
- **Frozen options.** The effective scan options (dialect, include and
  exclude patterns, encoding, namespace, schema file) and the archive's
  SHA-256 are copied into the scan when it is queued. Changing the source
  afterwards does not change a scan already requested. The scan records the
  analyzed revision: the archive's SHA-256 for uploads, the commit for Git
  sources later.
- **Restart.** A scan found `running` when the server starts was interrupted:
  it becomes `failed` with the code `SCAN_INTERRUPTED`, and it is never
  resumed silently. Queued scans start normally.
- **Bounded log.** A scan's log is kept up to 1 MB; beyond that it is
  truncated, and the scan says so.

### Uploaded archives

- **Raw body.** `POST /sources/{id}/upload` takes the archive as the request
  body, with the type `application/zip`. The server writes the stream to a
  temporary file and stops as soon as the maximum size is exceeded (200 MB by
  default). A `multipart/form-data` upload was rejected: it needs another
  dependency, and the web interface can send a file as a raw body.
- **Checked before it is kept.** An archive is accepted only if every entry
  passes these checks, and nothing is extracted while checking:
  - names are relative, without `..`, drive letters or backslashes;
  - no two names differ only by case;
  - entries are regular files or folders: no symbolic links, no special
    files, no encrypted entries;
  - the number of files, the size of each file, the total extracted size and
    the compression ratio of each file stay under their limits (50,000
    files, 20 MB, 2 GB and 100 by default).

  Sizes are measured by decompressing, not read from the headers, which may
  lie. A refused archive leaves no file behind. An archive inside the archive
  is an ordinary file: it is not extracted.
- **The same checks apply again at extraction**, in the scan process and
  under its limits, so an archive is never trusted because it was accepted
  once.
- **Every archive is kept**, as `archives/<source id>/<sha256>.zip` in the
  instance directory. An archive uploaded twice is stored once. A scan uses
  the source's latest archive, or an older one chosen by its SHA-256, so an
  old version can be scanned again. Deleting a source or a project stops its
  running scans, then deletes its archives. There is no retention policy yet.

### Reading the graph

- **Search, node details and coverage** read the normalized graph tables of
  the scan.
- **Lineage** reuses the engine: the server loads the scan's graph and calls
  `ivotrace.analysis.impact`, so the API and `ivotrace impact` give the same
  nodes, depths and categories. A small cache keeps the index of the most
  recently used scans. Recursive SQL queries were rejected for now: they
  would rewrite the traversal rules (path categories, control edges that
  affect a whole table) in SQL, for two databases. They remain an option if
  the load test shows that loading graphs is too slow.

## Consequences

- A pathological file or archive costs at most one scan slot for the
  duration of its limits; the server keeps answering.
- `psutil` becomes a dependency of the `server` extra (BSD-3-Clause license).
  The core and the CLI do not use it.
- The memory limit is a watch, not a ceiling set by the operating system: a
  very short spike can exceed it between two measurements. The time limit
  still bounds every scan.
- Scans survive neither a server restart nor a crash; they must be started
  again, which is visible in their status.
- The instance directory grows with every new archive until a retention
  policy exists. Backups of an instance must include the `archives` folder.
- Lineage requests load a whole graph in memory; the load test measures what
  this costs on 10,000 files.
