"""What runs inside a scan process: extract the archive, scan it, write the graph.

This process may be killed at any time (time limit, memory limit,
cancellation): it only writes in its own work folder, and the result file is
written last, atomically, so a half-finished scan never looks finished.
"""

from __future__ import annotations

import importlib
import json
import logging
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ivotrace.graph.serialize import dumps
from ivotrace.parsers.base import Parser
from ivotrace.resolve.catalog import CatalogError
from ivotrace.scanner import ScanError, ScanOptions, scan
from ivotrace.server.services.archives import (
    ArchiveInvalidError,
    ArchiveTooLargeError,
    extract_archive,
)
from ivotrace.server.workers.job import (
    SCAN_CRASHED,
    SCAN_ERROR,
    SCAN_NO_FILES,
    SCAN_OUT_OF_MEMORY,
    TRUNCATION_MARK,
    ScanJob,
)


class BoundedLog:
    """Append-only log file that stops at a size limit, with a visible mark."""

    def __init__(self, path: Path, limit: int) -> None:
        self._file = path.open("a", encoding="utf-8", newline="\n")
        self._limit = limit
        self._size = 0
        self.truncated = False

    def line(self, text: str) -> None:
        """Write one line, unless the limit is reached."""
        if self.truncated:
            return
        data = text.rstrip("\n") + "\n"
        size = len(data.encode("utf-8"))
        if self._size + size > self._limit:
            self.truncated = True
            self._file.write(TRUNCATION_MARK.format(limit=self._limit))
        else:
            self._size += size
            self._file.write(data)
        self._file.flush()

    def close(self) -> None:
        self._file.close()


class _LogHandler(logging.Handler):
    def __init__(self, log: BoundedLog) -> None:
        super().__init__(logging.INFO)
        self._log = log

    def emit(self, record: logging.LogRecord) -> None:
        self._log.line(f"{record.levelname.lower()}: {record.getMessage()}")


class _Refused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _parsers(spec: str | None) -> Mapping[str, Parser] | None:
    if spec is None:
        return None
    module, _, name = spec.partition(":")
    factory = getattr(importlib.import_module(module), name)
    parsers: Mapping[str, Parser] = factory()
    return parsers


def _scan_options(job: ScanJob) -> ScanOptions:
    options = job.options
    schema_path: Path | None = None
    if options.get("schema_file"):
        schema_path = job.source_dir.joinpath(*str(options["schema_file"]).split("/"))
        if not schema_path.is_file():
            raise _Refused(
                SCAN_ERROR, f"the schema file {options['schema_file']!r} is not in the archive"
            )
    return ScanOptions(
        dialect=options.get("dialect"),
        schema_path=schema_path,
        include=tuple(options.get("include") or ()),
        exclude=tuple(options.get("exclude") or ()),
        namespace=options.get("namespace"),
        encoding=options.get("encoding"),
        # The archive is untrusted: never run git in it (a hostile .git/config runs commands).
        detect_git_revision=False,
    )


def _run(job: ScanJob, log: BoundedLog) -> dict[str, Any]:
    job.source_dir.mkdir()
    if job.limits is None:
        raise _Refused(SCAN_ERROR, "the scan has no archive limits")
    try:
        contents = extract_archive(job.archive, job.source_dir, job.limits)
    except (ArchiveInvalidError, ArchiveTooLargeError) as exc:
        raise _Refused(exc.code, exc.message) from None
    log.line(f"extracted {contents.file_count} file(s), {contents.extracted_size} bytes")
    try:
        graph = scan(
            job.source_dir, _scan_options(job), parsers=_parsers(job.parsers), progress=log.line
        )
    except (ScanError, CatalogError) as exc:
        raise _Refused(SCAN_ERROR, str(exc)) from None
    if not graph.metadata.files:
        raise _Refused(
            SCAN_NO_FILES,
            "no file to analyze in the archive (patterns: *.sql, *.ddl, *.dml; see include)",
        )
    job.graph_file.write_text(dumps(graph), encoding="utf-8", newline="\n")
    severities: dict[str, int] = {}
    for entry in graph.coverage:
        severities[entry.severity.value] = severities.get(entry.severity.value, 0) + 1
    stats = {
        "files": len(graph.metadata.files),
        "datasets": len(graph.datasets),
        "transformations": len(graph.transformations),
        "edges": len(graph.edges),
        "coverage": dict(sorted(severities.items())),
    }
    entries = len(graph.coverage)
    log.line(
        f"scanned {stats['files']} file(s): {stats['datasets']} dataset(s), "
        f"{stats['edges']} edge(s), {entries} coverage entr{'y' if entries == 1 else 'ies'}"
    )
    return stats


def _write_result(job: ScanJob, result: dict[str, Any]) -> None:
    partial = job.result_file.with_suffix(".part")
    partial.write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    partial.replace(job.result_file)


def main(job: ScanJob) -> None:
    """Entry point of the scan process."""
    log = BoundedLog(job.log_file, job.log_limit)
    handler = _LogHandler(log)
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    try:
        stats = _run(job, log)
        result: dict[str, Any] = {"ok": True, "stats": stats}
    except _Refused as exc:
        log.line(f"error: {exc.message}")
        result = {"ok": False, "code": exc.code, "message": exc.message}
    except MemoryError:
        log.line("error: out of memory")
        result = {"ok": False, "code": SCAN_OUT_OF_MEMORY, "message": "the scan ran out of memory"}
    except BaseException as exc:  # the server must always learn why a scan failed
        log.line("error: unexpected failure\n" + traceback.format_exc())
        result = {"ok": False, "code": SCAN_CRASHED, "message": f"{type(exc).__name__}: {exc}"}
    result["log_truncated"] = log.truncated
    logging.getLogger().removeHandler(handler)
    log.close()
    _write_result(job, result)
