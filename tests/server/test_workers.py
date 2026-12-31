"""Scan processes: results, limits, cancellation and crashes (ADR 0009)."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from ivotrace import cli
from ivotrace.server.services.archives import ArchiveLimits
from ivotrace.server.workers.job import ScanJob, ScanOutcome
from ivotrace.server.workers.process import ProcessLimits, clean_up, run_job
from tests.conftest import CORPUS_SQL
from tests.server.test_archives import LIMITS, SQL, build

GENEROUS = ProcessLimits(timeout=120, memory=2 * 1024**3, poll_interval=0.2)


def _zip_folder(folder: Path, target: Path) -> Path:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(folder).as_posix())
    return target


def _job(tmp_path: Path, archive: Path, **fields: Any) -> ScanJob:
    return ScanJob(
        scan_id="scan-1",
        archive=archive,
        work_dir=tmp_path / "work",
        limits=fields.pop("limits", LIMITS),
        **fields,
    )


def _run(
    job: ScanJob, limits: ProcessLimits = GENEROUS, cancel: threading.Event | None = None
) -> tuple[ScanOutcome, float]:
    started = time.monotonic()
    outcome = run_job(job, limits, cancel or threading.Event())
    return outcome, time.monotonic() - started


def _run_bounded(job: ScanJob, limits: ProcessLimits, deadline: float) -> tuple[ScanOutcome, float]:
    """Run ``job``; fail (instead of hanging) if it is not over after ``deadline`` seconds."""
    cancel = threading.Event()
    results: list[tuple[ScanOutcome, float]] = []
    runner = threading.Thread(target=lambda: results.append(_run(job, limits, cancel)))
    runner.start()
    runner.join(timeout=deadline)
    if runner.is_alive():
        cancel.set()  # stop the runaway scan before failing
        runner.join(timeout=30)
        pytest.fail(f"the scan was still running after {deadline} seconds")
    [result] = results
    return result


def _archive(tmp_path: Path, *items: tuple[str, bytes]) -> Path:
    path = tmp_path / "upload.zip"
    path.write_bytes(build(*items))
    return path


@pytest.mark.parametrize("case", ["multi_file_view_chain", "non_lineage_and_encoding"])
def test_the_graph_is_the_one_of_ivotrace_scan(tmp_path: Path, case: str) -> None:
    # The scan process and the CLI give the same bytes for the same folder.
    folder = tmp_path / "corpus"
    shutil.copytree(CORPUS_SQL / case, folder)
    archive = _zip_folder(folder, tmp_path / "corpus.zip")
    expected = tmp_path / "cli.json"
    assert cli.main(["scan", str(folder), "--output", str(expected), "--quiet"]) == 0

    job = _job(tmp_path, archive)
    outcome, _ = _run(job)
    assert outcome.succeeded, outcome
    assert outcome.graph_file is not None
    assert outcome.graph_file.read_bytes() == expected.read_bytes()
    assert outcome.stats["files"] >= 1
    assert outcome.stats["edges"] > 0
    assert "extracted" in outcome.log
    assert "scanned" in outcome.log
    assert not outcome.log_truncated
    clean_up(job)
    assert not job.work_dir.exists()


def test_options_are_applied(tmp_path: Path) -> None:
    archive = _archive(
        tmp_path,
        ("etl/load.sql", SQL),
        ("tests/check.sql", SQL),
        ("catalog/schema.yml", b"tables: {}\n"),
    )
    options = {"dialect": "oracle", "exclude": ["tests/**"], "schema_file": "catalog/schema.yml"}
    outcome, _ = _run(_job(tmp_path, archive, options=options))
    assert outcome.succeeded, outcome
    assert outcome.graph_file is not None
    text = outcome.graph_file.read_text(encoding="utf-8")
    assert '"etl/load.sql"' in text
    assert "tests/check.sql" not in text
    assert '"dialect": "oracle"' in text


@pytest.mark.parametrize(
    ("items", "options", "code"),
    [
        ((("readme.md", b"# no SQL\n"),), {}, "SCAN_NO_FILES"),
        ((("a.sql", SQL),), {"schema_file": "missing.yml"}, "SCAN_ERROR"),
        (
            (("a.sql", SQL), ("bad.yml", b"tables: [unclosed")),
            {"schema_file": "bad.yml"},
            "SCAN_ERROR",
        ),
        ((("a.sql", SQL), ("../evil.sql", SQL)), {}, "ARCHIVE_INVALID"),
    ],
)
def test_failures_have_a_stable_code(
    tmp_path: Path, items: tuple[tuple[str, bytes], ...], options: dict[str, Any], code: str
) -> None:
    outcome, _ = _run(_job(tmp_path, _archive(tmp_path, *items), options=options))
    assert not outcome.succeeded
    assert outcome.error_code == code, outcome
    assert outcome.graph_file is None
    assert outcome.error
    assert outcome.error in outcome.log


def test_extraction_limits_apply_again_in_the_scan_process(tmp_path: Path) -> None:
    small = ArchiveLimits(**{**LIMITS.__dict__, "max_file_size": 10})
    outcome, _ = _run(_job(tmp_path, _archive(tmp_path, ("a.sql", SQL)), limits=small))
    assert outcome.error_code == "ARCHIVE_TOO_LARGE"


def test_a_scan_over_its_time_limit_is_killed(tmp_path: Path) -> None:
    job = _job(
        tmp_path, _archive(tmp_path, ("a.sql", SQL)), parsers="tests.server.fake_parsers:looping"
    )
    limits = ProcessLimits(timeout=3, memory=2 * 1024**3, poll_interval=0.2)
    outcome, elapsed = _run_bounded(job, limits, deadline=3 + 5)
    assert outcome.error_code == "SCAN_TIMEOUT"
    assert outcome.error == "the scan exceeded its time limit of 3 seconds"
    assert 3 <= elapsed < 3 + 5


def test_a_scan_over_its_memory_limit_is_killed(tmp_path: Path) -> None:
    job = _job(
        tmp_path, _archive(tmp_path, ("a.sql", SQL)), parsers="tests.server.fake_parsers:allocating"
    )
    limit = 400 * 1024**2
    outcome, elapsed = _run_bounded(
        job, ProcessLimits(timeout=120, memory=limit, poll_interval=0.2), deadline=60
    )
    assert outcome.error_code == "SCAN_OUT_OF_MEMORY"
    assert outcome.error == f"the scan exceeded its memory limit of {limit} bytes"
    assert elapsed < 60


def test_a_cancelled_scan_is_killed_quickly(tmp_path: Path) -> None:
    job = _job(
        tmp_path, _archive(tmp_path, ("a.sql", SQL)), parsers="tests.server.fake_parsers:looping"
    )
    cancel = threading.Event()
    results: list[tuple[ScanOutcome, float]] = []
    # The time limit only bounds the test if cancellation does not work.
    limits = ProcessLimits(timeout=20, memory=2 * 1024**3, poll_interval=0.2)
    runner = threading.Thread(target=lambda: results.append(_run(job, limits, cancel)))
    runner.start()
    time.sleep(3)  # the process has started and is looping
    cancelled_at = time.monotonic()
    cancel.set()
    runner.join(timeout=30)
    assert not runner.is_alive()
    [(outcome, _)] = results
    assert outcome.cancelled
    assert outcome.error_code == "SCAN_CANCELLED"
    assert time.monotonic() - cancelled_at < 5


def test_a_scan_process_that_dies_is_reported(tmp_path: Path) -> None:
    job = _job(
        tmp_path, _archive(tmp_path, ("a.sql", SQL)), parsers="tests.server.fake_parsers:exiting"
    )
    outcome, _ = _run(job)
    assert outcome.error_code == "SCAN_CRASHED"
    assert outcome.error == "the scan process stopped without a result"


def test_the_log_is_bounded(tmp_path: Path) -> None:
    job = _job(tmp_path, _archive(tmp_path, ("a.sql", SQL)), log_limit=60)
    outcome, _ = _run(job)
    assert outcome.succeeded
    assert outcome.log_truncated
    assert outcome.log.endswith("[log truncated: only the first 60 bytes are kept]\n")
    assert len(outcome.log.encode("utf-8")) <= 60 + 60


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_hostile_git_config_in_the_archive_is_never_run(tmp_path: Path) -> None:
    # A real repository whose config runs a command on "git status" (core.fsmonitor).
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.sql").write_bytes(SQL)
    marker = tmp_path / "pwned.txt"
    git = [
        "git",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "-c",
        "core.autocrlf=false",
    ]
    for args in (["init", "-q"], ["add", "a.sql"], ["commit", "-q", "-m", "x"]):
        subprocess.run([*git, *args], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "core.fsmonitor", f"echo pwned > '{marker.as_posix()}'; false"],
        cwd=repo,
        check=True,
    )
    archive = _zip_folder(repo, tmp_path / "repo.zip")

    outcome, _ = _run(_job(tmp_path, archive))
    assert outcome.succeeded, outcome
    assert not marker.exists()
    assert outcome.graph_file is not None
    metadata = json.loads(outcome.graph_file.read_text(encoding="utf-8"))["metadata"]
    assert metadata.get("source_commit") is None
