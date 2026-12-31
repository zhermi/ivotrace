from __future__ import annotations

from pathlib import Path

import pytest

from ivotrace.server.settings import SettingsError, default_data_dir, load_settings


def _config(data_dir: Path, text: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "config.toml").write_text(text, encoding="utf-8")


def test_defaults(tmp_path: Path) -> None:
    settings = load_settings(data_dir=tmp_path)
    assert settings.data_dir == tmp_path.resolve()
    assert (settings.host, settings.port, settings.unsafe_no_auth) == ("127.0.0.1", 8000, False)
    assert (
        settings.resolved_database_url
        == f"sqlite:///{(tmp_path / 'ivotrace.db').resolve().as_posix()}"
    )


def test_default_instance_directory_is_in_the_home_directory() -> None:
    assert default_data_dir() == Path.home() / ".ivotrace"


def test_option_beats_variable_beats_file_beats_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(tmp_path, "port = 8100\nhost = '127.0.0.2'\ndatabase_url = 'sqlite:///file.db'\n")
    from_file = load_settings(data_dir=tmp_path)
    assert (from_file.port, from_file.host, from_file.database_url) == (
        8100,
        "127.0.0.2",
        "sqlite:///file.db",
    )

    monkeypatch.setenv("IVOTRACE_PORT", "8200")
    from_variable = load_settings(data_dir=tmp_path)
    assert from_variable.port == 8200
    assert from_variable.host == "127.0.0.2"

    from_option = load_settings(data_dir=tmp_path, port=8300, host=None)
    assert from_option.port == 8300
    assert from_option.host == "127.0.0.2"


def test_the_instance_directory_comes_from_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(tmp_path / "from-env", "port = 8400\n")
    monkeypatch.setenv("IVOTRACE_DATA_DIR", str(tmp_path / "from-env"))
    settings = load_settings()
    assert settings.data_dir == (tmp_path / "from-env").resolve()
    assert settings.port == 8400
    assert load_settings(data_dir=tmp_path / "option").data_dir == (tmp_path / "option").resolve()


def test_the_file_cannot_move_the_instance_directory(tmp_path: Path) -> None:
    _config(tmp_path, "data_dir = '/elsewhere'\n")
    with pytest.raises(SettingsError, match="'data_dir' cannot be set in the configuration file"):
        load_settings(data_dir=tmp_path)


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ("prot = 8000\n", "prot: Extra inputs are not permitted"),
        ("port = 0\n", "port: Input should be greater than or equal to 1"),
        ("port = 'abc'\n", "port: Input should be a valid integer"),
    ],
)
def test_invalid_file_values_are_reported(tmp_path: Path, config: str, message: str) -> None:
    _config(tmp_path, config)
    with pytest.raises(SettingsError, match=message):
        load_settings(data_dir=tmp_path)


def test_invalid_variables_are_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IVOTRACE_PORT", "99999")
    with pytest.raises(SettingsError, match="port: Input should be less than or equal to 65535"):
        load_settings(data_dir=tmp_path)


def test_the_displayed_database_url_hides_the_password(tmp_path: Path) -> None:
    settings = load_settings(
        data_dir=tmp_path, database_url="postgresql+psycopg://ivo:s3cret@db:5432/ivotrace"
    )
    assert settings.display_database_url == "postgresql+psycopg://ivo:***@db:5432/ivotrace"
    assert "s3cret" not in repr(settings.display_database_url)


def test_the_displayed_sqlite_url_keeps_the_path_readable(tmp_path: Path) -> None:
    settings = load_settings(data_dir=tmp_path)
    assert settings.display_database_url == settings.resolved_database_url
    assert "%" not in settings.display_database_url


def test_scan_and_archive_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = load_settings(data_dir=tmp_path)
    assert defaults.scan_workers == 2
    assert defaults.scan_timeout == 30 * 60
    assert defaults.scan_memory_limit == 2 * 1024**3
    assert defaults.max_upload_size == 200 * 1024**2
    assert defaults.max_extracted_size == 2 * 1024**3
    assert defaults.max_file_size == 20 * 1024**2
    assert (defaults.max_archive_files, defaults.max_compression_ratio) == (50_000, 100)

    _config(tmp_path, "max_upload_size = '50MiB'\nscan_workers = 4\nscan_timeout = 600\n")
    from_file = load_settings(data_dir=tmp_path)
    assert from_file.max_upload_size == 50 * 1024**2
    assert (from_file.scan_workers, from_file.scan_timeout) == (4, 600)

    monkeypatch.setenv("IVOTRACE_MAX_UPLOAD_SIZE", "10MB")  # decimal unit
    monkeypatch.setenv("IVOTRACE_SCAN_WORKERS", "3")
    from_variable = load_settings(data_dir=tmp_path)
    assert from_variable.max_upload_size == 10_000_000
    assert (from_variable.scan_workers, from_variable.scan_timeout) == (3, 600)

    assert load_settings(data_dir=tmp_path, scan_workers=1).scan_workers == 1


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("scan_workers", 0),
        ("scan_timeout", 0),
        ("scan_memory_limit", "0B"),
        ("max_upload_size", -1),
        ("max_extracted_size", 0),
        ("max_file_size", "0B"),
        ("max_archive_files", 0),
        ("max_compression_ratio", 0),
        ("max_upload_size", "a lot"),
    ],
)
def test_limits_must_be_positive(tmp_path: Path, name: str, value: object) -> None:
    with pytest.raises(SettingsError, match=name):
        load_settings(data_dir=tmp_path, **{name: value})
