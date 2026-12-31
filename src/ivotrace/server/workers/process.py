"""Start a scan in a new process and watch it: time limit, memory limit, cancellation.

The process is started with the ``spawn`` method on every system, so it
shares no state with the server. Its resident memory, children included, is
measured every ``poll_interval`` seconds with ``psutil``; this is a watch, so
a very short spike may exceed the limit between two measurements
(ADR 0009). A scan over a limit, or cancelled, is killed with its children.
"""

from __future__ import annotations

import json
import multiprocessing
import shutil
import threading
import time
from dataclasses import dataclass
from typing import Any

import psutil

from ivotrace.server.workers import child
from ivotrace.server.workers.job import (
    SCAN_CANCELLED,
    SCAN_CRASHED,
    SCAN_OUT_OF_MEMORY,
    SCAN_TIMEOUT,
    TRUNCATION_MARK,
    ScanJob,
    ScanOutcome,
)

_SPAWN = multiprocessing.get_context("spawn")


@dataclass(frozen=True)
class ProcessLimits:
    """Limits of one scan process."""

    timeout: float
    """Seconds."""
    memory: int
    """Bytes of resident memory, children included."""
    poll_interval: float = 0.5


def _tree(process: psutil.Process) -> list[psutil.Process]:
    try:
        return [process, *process.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def _memory(process: psutil.Process) -> int:
    total = 0
    for member in _tree(process):
        try:
            total += member.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return total


def _kill_tree(process: multiprocessing.process.BaseProcess, watched: psutil.Process) -> None:
    """Kill the scan process and its children, and reap them.

    The scan process itself is killed and reaped through ``multiprocessing``:
    on Linux, letting ``psutil`` wait for it would reap it behind
    ``multiprocessing``'s back, which then believes it still runs.
    """
    children = _tree(watched)[1:]
    process.kill()
    for member in children:
        try:
            member.kill()
        except psutil.NoSuchProcess:
            continue
    psutil.wait_procs(children, timeout=5)
    process.join(5)


def _read_log(job: ScanJob) -> tuple[str, bool]:
    try:
        # The scan process stops writing at the limit; read a little more for the mark.
        with job.log_file.open("r", encoding="utf-8", errors="replace", newline="") as file:
            text = file.read(job.log_limit + len(TRUNCATION_MARK) + 32)
    except FileNotFoundError:
        return "", False
    mark = TRUNCATION_MARK.format(limit=job.log_limit)
    return text, text.endswith(mark)


def _read_result(job: ScanJob) -> dict[str, Any] | None:
    try:
        result = json.loads(job.result_file.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return result if isinstance(result, dict) else None


_REASONS = {
    SCAN_CANCELLED: "the scan was cancelled",
    SCAN_TIMEOUT: "the scan exceeded its time limit of {timeout:g} seconds",
    SCAN_OUT_OF_MEMORY: "the scan exceeded its memory limit of {memory} bytes",
}


def run_job(job: ScanJob, limits: ProcessLimits, cancel: threading.Event) -> ScanOutcome:
    """Run ``job`` in a new process until it ends, is killed or is cancelled.

    Blocks the calling thread (the dispatcher runs one thread per scan). The
    work folder is left in place: the caller reads the graph, then calls
    :func:`clean_up`.
    """
    job.work_dir.mkdir(parents=True, exist_ok=False)
    process = _SPAWN.Process(
        target=child.main, args=(job,), name=f"ivotrace-scan-{job.scan_id}", daemon=True
    )
    process.start()
    started = time.monotonic()
    assert process.pid is not None
    watched = psutil.Process(process.pid)
    reason: str | None = None
    while process.is_alive():
        if cancel.is_set():
            reason = SCAN_CANCELLED
        elif time.monotonic() - started > limits.timeout:
            reason = SCAN_TIMEOUT
        elif _memory(watched) > limits.memory:
            reason = SCAN_OUT_OF_MEMORY
        if reason is not None:
            _kill_tree(process, watched)
            break
        process.join(limits.poll_interval)
    process.join()
    process.close()

    log, truncated = _read_log(job)
    if reason is not None:
        message = _REASONS[reason].format(timeout=limits.timeout, memory=limits.memory)
        return ScanOutcome(False, reason, message, log, truncated)
    result = _read_result(job)
    if result is None:
        return ScanOutcome(
            False, SCAN_CRASHED, "the scan process stopped without a result", log, truncated
        )
    truncated = truncated or bool(result.get("log_truncated"))
    if not result.get("ok"):
        return ScanOutcome(
            False, str(result.get("code")), str(result.get("message")), log, truncated
        )
    return ScanOutcome(
        True,
        log=log,
        log_truncated=truncated,
        graph_file=job.graph_file,
        stats=dict(result.get("stats") or {}),
    )


def clean_up(job: ScanJob) -> None:
    """Remove the work folder of a job (extracted files, log, graph)."""
    shutil.rmtree(job.work_dir, ignore_errors=True)
