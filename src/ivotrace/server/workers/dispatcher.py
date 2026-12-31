"""Run queued scans, at most ``scan_workers`` at a time (ADR 0009).

The dispatcher is a thread of the server process. It claims the oldest
queued scan, then runs it in a thread of its own, which starts the scan
process, waits for it and records the outcome in one short transaction.
The instance lock guarantees that a single dispatcher uses a database.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from ivotrace.graph.serialize import loads
from ivotrace.server.db.models import Scan, ScanStatus
from ivotrace.server.services import scans
from ivotrace.server.services.archives import ArchiveLimits, archive_path
from ivotrace.server.services.graphs import store_graph
from ivotrace.server.settings import ServerSettings
from ivotrace.server.workers.job import SCAN_CRASHED, SCAN_INTERRUPTED, ScanJob, ScanOutcome
from ivotrace.server.workers.process import ProcessLimits, clean_up, run_job

logger = logging.getLogger(__name__)

IDLE_POLL = 1.0
"""Seconds between two looks at the queue when nothing wakes the dispatcher."""


def scans_dir(data_dir: Path) -> Path:
    """Work folders of the running scans; emptied when the server starts."""
    return data_dir / "tmp" / "scans"


@dataclass
class _Running:
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)


class Dispatcher:
    """Starts queued scans and watches the running ones."""

    def __init__(
        self,
        settings: ServerSettings,
        sessions: sessionmaker[Session],
        *,
        parsers: str | None = None,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._parsers = parsers
        self._limits = ProcessLimits(
            timeout=float(settings.scan_timeout), memory=int(settings.scan_memory_limit)
        )
        self._archive_limits = ArchiveLimits.from_settings(settings)
        self._running: dict[str, _Running] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Mark interrupted scans as failed, then start dispatching."""
        with self._sessions() as session:
            interrupted = scans.mark_interrupted(session)
        if interrupted:
            logger.warning("%d scan(s) were interrupted by a stop of the server", interrupted)
        shutil.rmtree(scans_dir(self._settings.data_dir), ignore_errors=True)
        self._thread = threading.Thread(target=self._loop, name="ivotrace-dispatcher", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        """Look at the queue now (a scan was requested)."""
        self._wake.set()

    def cancel(self, scan_id: str) -> bool:
        """Ask a running scan to stop; return whether it was running here."""
        with self._lock:
            running = self._running.get(scan_id)
        if running is None:
            return False
        running.cancel.set()
        return True

    def cancel_and_wait(self, scan_ids: Iterable[str], timeout: float = 30) -> None:
        """Stop these scans and wait until their processes are gone (before deleting files)."""
        waiting = []
        for scan_id in scan_ids:
            with self._lock:
                running = self._running.get(scan_id)
            if running is not None:
                running.cancel.set()
                waiting.append(running)
        for running in waiting:
            running.done.wait(timeout)

    def running_count(self) -> int:
        """Number of scans running now."""
        with self._lock:
            return len(self._running)

    def stop(self) -> None:
        """Kill the running scans (they are recorded as interrupted) and stop dispatching."""
        self._stopping.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        with self._lock:
            running = list(self._running.values())
        for item in running:
            item.cancel.set()
        for item in running:
            item.done.wait(30)

    def _loop(self) -> None:
        while not self._stopping.is_set():
            try:
                self._start_queued()
            except Exception:  # the dispatcher must survive a database hiccup
                logger.exception("cannot start queued scans")
            self._wake.wait(IDLE_POLL)
            self._wake.clear()

    def _start_queued(self) -> None:
        while not self._stopping.is_set() and self.running_count() < self._settings.scan_workers:
            # Claim and register under the lock: a cancellation then always finds the scan.
            with self._lock, self._sessions() as session:
                scan = scans.claim_next(session)
                if scan is None:
                    return
                job = self._job(scan)
                running = _Running()
                self._running[job.scan_id] = running
            threading.Thread(
                target=self._run,
                args=(job, running),
                name=f"ivotrace-scan-{job.scan_id}",
                daemon=True,
            ).start()

    def _job(self, scan: Scan) -> ScanJob:
        assert scan.revision is not None
        return ScanJob(
            scan_id=scan.id,
            archive=archive_path(self._settings.data_dir, scan.source_id, scan.revision),
            work_dir=scans_dir(self._settings.data_dir) / scan.id,
            options=dict(scan.options),
            limits=self._archive_limits,
            parsers=self._parsers,
        )

    def _run(self, job: ScanJob, running: _Running) -> None:
        try:
            outcome = run_job(job, self._limits, running.cancel)
            self._record(job, outcome)
        except Exception as exc:
            logger.exception("scan %s failed unexpectedly", job.scan_id)
            self._record_failure(job.scan_id, SCAN_CRASHED, f"{type(exc).__name__}: {exc}")
        finally:
            clean_up(job)
            with self._lock:
                self._running.pop(job.scan_id, None)
            running.done.set()
            self._wake.set()  # a slot is free

    def _record(self, job: ScanJob, outcome: ScanOutcome) -> None:
        with self._sessions() as session:
            if outcome.succeeded:
                assert outcome.graph_file is not None
                graph = loads(outcome.graph_file.read_text(encoding="utf-8"))
                if session.get(Scan, job.scan_id) is None:
                    return  # deleted with its source meanwhile
                store_graph(session, job.scan_id, graph)
                scans.finish(
                    session,
                    job.scan_id,
                    ScanStatus.SUCCEEDED,
                    log=outcome.log,
                    log_truncated=outcome.log_truncated,
                    stats=outcome.stats,
                )
            elif outcome.cancelled and self._stopping.is_set():
                scans.finish(
                    session,
                    job.scan_id,
                    ScanStatus.FAILED,
                    log=outcome.log,
                    log_truncated=outcome.log_truncated,
                    error_code=SCAN_INTERRUPTED,
                    error="the server stopped while the scan was running; start it again",
                )
            else:
                scans.finish(
                    session,
                    job.scan_id,
                    ScanStatus.CANCELLED if outcome.cancelled else ScanStatus.FAILED,
                    log=outcome.log,
                    log_truncated=outcome.log_truncated,
                    error_code=outcome.error_code,
                    error=outcome.error,
                )
            session.commit()

    def _record_failure(self, scan_id: str, code: str, message: str) -> None:
        try:
            with self._sessions() as session:
                session.rollback()
                scans.finish(
                    session,
                    scan_id,
                    ScanStatus.FAILED,
                    log="",
                    log_truncated=False,
                    error_code=code,
                    error=message,
                )
                session.commit()
        except Exception:
            logger.exception("cannot record the failure of scan %s", scan_id)
