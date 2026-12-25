from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ivotrace.server.app import create_app
from ivotrace.server.instance import InstanceLock, InstanceLockedError
from ivotrace.server.settings import ServerSettings, load_settings

HOLD_LOCK = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from ivotrace.server.instance import InstanceLock\n"
    "lock = InstanceLock(Path(sys.argv[1]))\n"
    "lock.acquire()\n"
    "print('locked', flush=True)\n"
    "time.sleep(120)\n"
)


def test_the_lock_creates_the_instance_directory(tmp_path: Path) -> None:
    data_dir = tmp_path / "a" / "b"
    with InstanceLock(data_dir) as lock:
        assert lock.held
        assert (data_dir / "instance.lock").is_file()
        if os.name == "posix":
            assert data_dir.stat().st_mode & 0o777 == 0o700
    assert not lock.held


def test_a_second_lock_on_the_same_directory_fails(tmp_path: Path) -> None:
    with InstanceLock(tmp_path), pytest.raises(InstanceLockedError, match="already using"):
        InstanceLock(tmp_path).acquire()
    with InstanceLock(tmp_path):  # released, so it can be taken again
        pass


def test_two_directories_do_not_conflict(tmp_path: Path) -> None:
    with InstanceLock(tmp_path / "one"), InstanceLock(tmp_path / "two"):
        pass


def test_another_process_cannot_take_the_lock_until_it_dies(tmp_path: Path) -> None:
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD_LOCK, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "locked"
        with pytest.raises(InstanceLockedError):
            InstanceLock(tmp_path).acquire()
    finally:
        holder.kill()  # no clean release: the system must free the lock
        holder.wait()
    deadline = time.monotonic() + 10
    while True:
        try:
            with InstanceLock(tmp_path):
                break
        except InstanceLockedError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


def test_a_second_server_on_the_same_instance_fails_at_startup(
    settings: ServerSettings,
) -> None:
    with TestClient(create_app(settings)):
        second = TestClient(create_app(settings))
        with pytest.raises(InstanceLockedError), second:
            pass
    other = load_settings(data_dir=settings.data_dir)
    with TestClient(create_app(other)) as client:
        assert client.get("/api/v1/health").status_code == 200
