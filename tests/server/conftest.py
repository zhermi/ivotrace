from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason='needs the server extra: uv sync or pip install ".[server]"')

from fastapi.testclient import TestClient

from ivotrace.server.app import create_app
from ivotrace.server.settings import ENV_PREFIX, ServerSettings, load_settings


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The developer's own IVOTRACE_* variables must not change the tests."""
    import os

    for name in list(os.environ):
        if name.upper().startswith(ENV_PREFIX):
            monkeypatch.delenv(name)


@pytest.fixture
def settings(tmp_path: Path) -> ServerSettings:
    return load_settings(data_dir=tmp_path / "instance")


@pytest.fixture
def client(settings: ServerSettings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client
