"""What a scan process receives and what it leaves behind.

The scan process gets a :class:`ScanJob` and writes three files in the job's
work folder: its log, a small result file, and the graph when it succeeds.
Everything here can be pickled, as the job crosses a process boundary.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ivotrace.server.services.archives import ArchiveLimits

LOG_FILE = "scan.log"
RESULT_FILE = "result.json"
GRAPH_FILE = "lineage.json"
SOURCE_FOLDER = "src"
LOG_LIMIT = 1024 * 1024
"""Bytes of log kept per scan (ADR 0009)."""
TRUNCATION_MARK = "[log truncated: only the first {limit} bytes are kept]\n"

SCAN_TIMEOUT = "SCAN_TIMEOUT"
SCAN_OUT_OF_MEMORY = "SCAN_OUT_OF_MEMORY"
SCAN_CANCELLED = "SCAN_CANCELLED"
SCAN_CRASHED = "SCAN_CRASHED"
SCAN_ERROR = "SCAN_ERROR"
SCAN_NO_FILES = "SCAN_NO_FILES"
SCAN_INTERRUPTED = "SCAN_INTERRUPTED"


@dataclass(frozen=True)
class ScanJob:
    """A scan to run: which archive, with which options and limits."""

    scan_id: str
    archive: Path
    work_dir: Path
    """Empty folder owned by the job; removed by the server afterwards."""
    options: dict[str, Any] = field(default_factory=dict)
    """Frozen options: dialect, include, exclude, encoding, namespace, schema_file."""
    limits: ArchiveLimits | None = None
    log_limit: int = LOG_LIMIT
    parsers: str | None = None
    """``module:function`` returning the parsers to use; the installed ones when ``None``.

    Only tests set it, to run parsers that loop, allocate or crash.
    """

    @property
    def log_file(self) -> Path:
        return self.work_dir / LOG_FILE

    @property
    def result_file(self) -> Path:
        return self.work_dir / RESULT_FILE

    @property
    def graph_file(self) -> Path:
        return self.work_dir / GRAPH_FILE

    @property
    def source_dir(self) -> Path:
        return self.work_dir / SOURCE_FOLDER


@dataclass(frozen=True)
class ScanOutcome:
    """How a scan process ended."""

    succeeded: bool
    error_code: str | None = None
    """Stable code of the failure, e.g. ``SCAN_TIMEOUT``; ``None`` on success."""
    error: str | None = None
    log: str = ""
    log_truncated: bool = False
    graph_file: Path | None = None
    """The canonical ``lineage.json``, when the scan succeeded."""
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def cancelled(self) -> bool:
        return self.error_code == SCAN_CANCELLED
