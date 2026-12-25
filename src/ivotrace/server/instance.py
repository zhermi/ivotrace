"""Instance directory: creation and the "one server per directory" lock.

The lock is an operating-system lock on ``instance.lock`` (``flock`` on POSIX,
``msvcrt.locking`` on Windows). The system releases it when the process
ends, even after a crash, so a stale lock file never blocks a restart.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import TracebackType
from typing import IO

LOCK_FILE = "instance.lock"


class InstanceLockedError(RuntimeError):
    """Another server already uses this instance directory."""


if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: IO[bytes]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: IO[bytes]) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def prepare_data_dir(data_dir: Path) -> None:
    """Create the instance directory; on POSIX only its owner can read it."""
    data_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        data_dir.chmod(0o700)


class InstanceLock:
    """Exclusive lock on an instance directory, held while the server runs."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.path = data_dir / LOCK_FILE
        self._handle: IO[bytes] | None = None

    @property
    def held(self) -> bool:
        """Whether this object currently holds the lock."""
        return self._handle is not None

    def acquire(self) -> None:
        """Take the lock, or raise :class:`InstanceLockedError` without waiting."""
        if self._handle is not None:
            return
        prepare_data_dir(self.data_dir)
        handle = self.path.open("a+b")
        if not _try_lock(handle):
            handle.close()
            raise InstanceLockedError(
                f"another IvoTrace server is already using {self.data_dir} "
                f"(lock file {self.path}); stop it, or choose another directory "
                "with --data-dir"
            )
        self._handle = handle

    def release(self) -> None:
        """Release the lock if it is held."""
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                _unlock(handle)
            finally:
                handle.close()

    def __enter__(self) -> InstanceLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()
