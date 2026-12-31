from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from ivotrace import cli
from ivotrace.server import runner
from ivotrace.server.db import migrate
from ivotrace.server.db.session import create_db_engine
from ivotrace.server.instance import InstanceLock


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Calls to run_server, instead of starting Uvicorn."""
    calls: list[dict[str, Any]] = []

    def fake_run(settings: Any, *, reload: bool, log_level: str) -> None:
        calls.append({"settings": settings, "reload": reload, "log_level": log_level})

    monkeypatch.setattr(runner, "run_server", fake_run)
    return calls


def test_serve_migrates_then_starts(
    tmp_path: Path, started: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["serve", "--data-dir", str(tmp_path), "--port", "8123"]) == 0
    [call] = started
    settings = call["settings"]
    assert (settings.data_dir, settings.host, settings.port) == (
        tmp_path.resolve(),
        "127.0.0.1",
        8123,
    )
    assert (call["reload"], call["log_level"]) == (False, "info")
    err = capsys.readouterr().err
    assert "server on http://127.0.0.1:8123 (API documentation: http://127.0.0.1:8123/docs)" in err
    engine = create_db_engine(settings.resolved_database_url)
    assert migrate.schema_state(engine).up_to_date
    engine.dispose()


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "ivotrace.example"])
def test_a_non_local_address_is_refused(
    tmp_path: Path, host: str, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["serve", "--data-dir", str(tmp_path), "--host", host]) == 1
    assert started == []
    assert f"refusing to listen on {host}" in capsys.readouterr().err
    assert not (tmp_path / "ivotrace.db").exists()


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "localhost", "::1", "[::1]"])
def test_local_addresses(host: str) -> None:
    assert runner.is_local_host(host)


def test_unsafe_no_auth_allows_it_with_a_warning(
    tmp_path: Path, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["serve", "--data-dir", str(tmp_path), "--host", "0.0.0.0", "--unsafe-no-auth"]
    assert cli.main(args) == 0
    assert len(started) == 1
    assert "WARNING: the server listens on 0.0.0.0 without authentication" in (
        capsys.readouterr().err
    )


def test_the_policy_also_applies_to_the_configuration(
    tmp_path: Path, started: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "config.toml").write_text("host = '0.0.0.0'\n", encoding="utf-8")
    assert cli.main(["serve", "--data-dir", str(tmp_path)]) == 1
    monkeypatch.setenv("IVOTRACE_UNSAFE_NO_AUTH", "true")
    assert cli.main(["serve", "--data-dir", str(tmp_path)]) == 0


def test_serve_fails_cleanly_when_the_instance_is_in_use(
    tmp_path: Path, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    with InstanceLock(tmp_path):
        assert cli.main(["serve", "--data-dir", str(tmp_path)]) == 2
    assert started == []
    assert "another IvoTrace server is already using" in capsys.readouterr().err


def test_serve_refuses_a_database_from_a_newer_version(
    tmp_path: Path, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["db", "upgrade", "--data-dir", str(tmp_path)]) == 0
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'ivotrace.db').as_posix()}")
    with engine.begin() as connection:
        connection.exec_driver_sql("UPDATE alembic_version SET version_num = '9999'")
    engine.dispose()
    assert cli.main(["serve", "--data-dir", str(tmp_path)]) == 2
    assert started == []
    assert "upgraded by a newer version" in capsys.readouterr().err


def test_an_unreachable_database_does_not_print_its_password(
    tmp_path: Path,
    started: list[Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "IVOTRACE_DATABASE_URL", "postgresql+psycopg://ivo:s3cret@127.0.0.1:1/ivotrace"
    )
    assert cli.main(["serve", "--data-dir", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "cannot open the database postgresql+psycopg://ivo:***@127.0.0.1:1/ivotrace" in err
    assert "s3cret" not in err


def test_invalid_settings_are_usage_errors(
    tmp_path: Path, started: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["serve", "--data-dir", str(tmp_path), "--port", "70000"]) == 1
    assert "port: Input should be less than or equal to 65535" in capsys.readouterr().err


def test_missing_server_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("ivotrace.server.missing_server_modules", lambda: ["fastapi"])
    for args in (["serve"], ["db", "upgrade"]):
        assert cli.main(args) == 1
        assert 'pip install "ivotrace[server]"' in capsys.readouterr().err


def test_db_upgrade(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["db", "upgrade", "--data-dir", str(tmp_path)]) == 0
    assert f"is at schema revision {migrate.head_revision()}" in capsys.readouterr().err
    assert cli.main(["db", "upgrade", "--data-dir", str(tmp_path), "-q"]) == 0
    assert capsys.readouterr().err == ""


def test_log_levels_and_reload(tmp_path: Path, started: list[dict[str, Any]]) -> None:
    cli.main(["serve", "--data-dir", str(tmp_path), "-q"])
    cli.main(["serve", "--data-dir", str(tmp_path), "-v", "--reload"])
    assert [(c["log_level"], c["reload"]) for c in started] == [
        ("warning", False),
        ("debug", True),
    ]


# Requests to the test server must not go through a proxy configured on the machine.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def test_the_real_server_answers(tmp_path: Path) -> None:
    port = _free_port()
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "ivotrace",
            "serve",
            "--data-dir",
            str(tmp_path),
            "--port",
            str(port),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with _LOCAL.open(f"http://127.0.0.1:{port}/api/v1/ready", timeout=2) as r:
                    body = json.loads(r.read())
                break
            except OSError:
                if server.poll() is not None or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        assert body == {
            "status": "ready",
            "database": "ok",
            "schema_revision": migrate.head_revision(),
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/projects",
            data=json.dumps({"name": "warehouse"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with _LOCAL.open(request, timeout=5) as r:
            assert r.status == 201
        # A second server on the same instance refuses to start.
        assert cli.main(["serve", "--data-dir", str(tmp_path), "--port", str(_free_port())]) == 2
    finally:
        server.terminate()
        server.wait(timeout=30)
