"""Checks and extraction of uploaded archives, against crafted hostile archives."""

from __future__ import annotations

import io
import stat
import struct
import warnings
import zipfile
from pathlib import Path

import pytest

from ivotrace.server.services import archives
from ivotrace.server.services.archives import (
    ArchiveInvalidError,
    ArchiveLimits,
    ArchiveTooLargeError,
    check_archive,
    extract_archive,
)

LIMITS = ArchiveLimits(
    max_upload_size=10 * 1024 * 1024,
    max_extracted_size=8 * 1024 * 1024,
    max_file_size=4 * 1024 * 1024,
    max_files=100,
    max_ratio=100,
)
SQL = b"INSERT INTO t SELECT a FROM s;\n"


def entry(
    name: str, *, unix_mode: int | None = None, dos_attributes: int | None = None
) -> zipfile.ZipInfo:
    """An entry whose name is written exactly as given (no separator conversion)."""
    info = zipfile.ZipInfo("placeholder", date_time=(2026, 12, 31, 0, 0, 0))
    info.filename = name  # set after construction: kept as is, even with '\\'
    info.compress_type = zipfile.ZIP_DEFLATED
    # By default, what Python writes on Linux: Unix permissions without a file type,
    # whatever the system running the tests.
    info.create_system = 3
    info.external_attr = 0o600 << 16
    if unix_mode is not None:
        info.create_system = 3
        info.external_attr = unix_mode << 16
    if dos_attributes is not None:
        info.create_system = 0
        info.external_attr = dos_attributes
    return info


def build(*items: tuple[str | zipfile.ZipInfo, bytes]) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # Hostile archives repeat names on purpose.
        warnings.filterwarnings("ignore", "Duplicate name", UserWarning)
        for name, data in items:
            archive.writestr(entry(name) if isinstance(name, str) else name, data)
    return buffer.getvalue()


def write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "upload.zip"
    path.write_bytes(data)
    return path


def refused(
    tmp_path: Path, data: bytes, limits: ArchiveLimits = LIMITS
) -> ArchiveInvalidError | ArchiveTooLargeError:
    path = write(tmp_path, data)
    with pytest.raises((ArchiveInvalidError, ArchiveTooLargeError)) as checked:
        check_archive(path, limits)
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(type(checked.value)):
        extract_archive(path, target, limits)
    # Nothing was ever written outside the extraction folder.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out", "upload.zip"]
    error = checked.value
    assert isinstance(error, (ArchiveInvalidError, ArchiveTooLargeError))
    return error


def test_a_valid_archive_is_checked_and_extracted(tmp_path: Path) -> None:
    nested = build(("inner.sql", SQL))
    data = build(
        ("etl/", b""),
        ("etl/load.sql", SQL),
        ("etl/sub/report.sql", SQL * 3),
        ("README.md", b"# Hello\n"),
        ("vendor/other.zip", nested),
    )
    path = write(tmp_path, data)
    contents = check_archive(path, LIMITS)
    assert contents.file_count == 4
    assert contents.extracted_size == len(SQL) * 4 + len(b"# Hello\n") + len(nested)

    target = tmp_path / "out"
    target.mkdir()
    assert extract_archive(path, target, LIMITS) == contents
    files = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert files == ["README.md", "etl/load.sql", "etl/sub/report.sql", "vendor/other.zip"]
    assert (target / "etl" / "sub" / "report.sql").read_bytes() == SQL * 3
    # An archive inside the archive is an ordinary file: it is not extracted.
    assert (target / "vendor" / "other.zip").read_bytes() == nested


def test_explicit_folders_and_regular_unix_files_are_accepted(tmp_path: Path) -> None:
    data = build(
        (entry("a/", unix_mode=stat.S_IFDIR | 0o755), b""),
        (entry("a/x.sql", unix_mode=stat.S_IFREG | 0o644), SQL),
        (entry("a/y.sql", dos_attributes=0x20), SQL),  # "archive" attribute of Windows
        (entry("a/z.sql", unix_mode=0o600), SQL),  # permissions without a file type
        ("a/", b""),  # the same folder twice is harmless
    )
    assert check_archive(write(tmp_path, data), LIMITS).file_count == 3


@pytest.mark.parametrize(
    "name",
    [
        "../evil.sql",
        "etl/../../evil.sql",
        "/etc/evil.sql",
        "C:/evil.sql",
        "c:evil.sql",
        "etl\\..\\evil.sql",
        "etl\\load.sql",
        "etl//load.sql",
        "./load.sql",
        "etl/./load.sql",
        "load.sql\x00.txt",
        "load.sql:hidden",
        "NUL.sql",
        "etl/con",
        "COM1.txt",
        "trailing.",
        "trailing ",
        "what?.sql",
        "line\nbreak.sql",
    ],
)
def test_unsafe_or_unportable_names_are_refused(tmp_path: Path, name: str) -> None:
    error = refused(tmp_path, build(("ok.sql", SQL), (name, SQL)))
    assert error.code == "ARCHIVE_INVALID"
    assert "\x00" not in error.message


@pytest.mark.parametrize(
    ("info", "reason"),
    [
        (entry("link.sql", unix_mode=stat.S_IFLNK | 0o777), "symbolic link"),
        (entry("fifo", unix_mode=stat.S_IFIFO | 0o644), "special file"),
        (entry("device", unix_mode=stat.S_IFCHR | 0o644), "special file"),
        (entry("socket", unix_mode=stat.S_IFSOCK | 0o644), "special file"),
        (entry("junction", dos_attributes=0x400 | 0x10), "symbolic link"),
    ],
)
def test_links_and_special_files_are_refused(
    tmp_path: Path, info: zipfile.ZipInfo, reason: str
) -> None:
    error = refused(tmp_path, build((info, b"/etc/passwd")))
    assert error.code == "ARCHIVE_INVALID"
    assert reason in error.message


def _mark_encrypted(data: bytes) -> bytes:
    """Set the "encrypted" flag in the headers (zipfile cannot write encrypted entries)."""
    patched = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = patched.find(signature)
        assert position >= 0
        flags = struct.unpack_from("<H", patched, position + offset)[0]
        struct.pack_into("<H", patched, position + offset, flags | 0x1)
    return bytes(patched)


def test_encrypted_entries_are_refused(tmp_path: Path) -> None:
    error = refused(tmp_path, _mark_encrypted(build(("secret.sql", SQL))))
    assert error.details == {"reason": "encrypted entries are not allowed", "entry": "secret.sql"}


@pytest.mark.parametrize(
    "names",
    [
        ["load.sql", "load.sql"],
        ["Load.sql", "load.SQL"],
        ["etl", "etl/load.sql"],  # a file, then a path inside it
        ["etl/load.sql", "ETL"],  # a folder, then a file with its name
        ["etl/load.sql", "Etl/Load.sql"],
    ],
)
def test_colliding_names_are_refused(tmp_path: Path, names: list[str]) -> None:
    error = refused(tmp_path, build(*((name, SQL) for name in names)))
    assert error.code == "ARCHIVE_INVALID"


def test_too_many_files(tmp_path: Path) -> None:
    limits = ArchiveLimits(**{**LIMITS.__dict__, "max_files": 3})
    error = refused(tmp_path, build(*((f"f{i}.sql", SQL) for i in range(4))), limits)
    assert error.code == "ARCHIVE_TOO_LARGE"
    assert error.details["limit"] == "max_archive_files"


def test_a_huge_central_directory_is_refused_before_it_is_read(tmp_path: Path) -> None:
    # 2 files allowed: 1 KiB of central directory; 2 long names exceed it.
    limits = ArchiveLimits(**{**LIMITS.__dict__, "max_files": 2})
    error = refused(tmp_path, build(("a" * 600, SQL), ("b" * 600, SQL)), limits)
    assert error.details["limit"] == "max_archive_files"


def test_a_file_larger_than_the_limit(tmp_path: Path) -> None:
    limits = ArchiveLimits(**{**LIMITS.__dict__, "max_file_size": 1000})
    error = refused(tmp_path, build(("big.sql", b"x" * 1001)), limits)
    assert error.details == {"limit": "max_file_size", "value": 1000, "entry": "big.sql"}


def test_the_total_extracted_size(tmp_path: Path) -> None:
    limits = ArchiveLimits(**{**LIMITS.__dict__, "max_extracted_size": 1500})
    error = refused(tmp_path, build(("a.sql", b"a" * 1000), ("b.sql", b"b" * 1000)), limits)
    assert error.details["limit"] == "max_extracted_size"


def test_an_excessive_compression_ratio(tmp_path: Path) -> None:
    error = refused(tmp_path, build(("zeros.sql", bytes(3 * 1024 * 1024))))
    assert error.details["limit"] == "max_compression_ratio"


def _lie_about_sizes(data: bytes, size: int) -> bytes:
    """Rewrite the uncompressed size in the local and central headers."""
    patched = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        position = patched.find(signature)
        assert position >= 0
        struct.pack_into("<I", patched, position + offset, size)
    return bytes(patched)


def test_a_header_that_lies_about_the_size_is_refused(tmp_path: Path) -> None:
    # The header announces 10 bytes; the data expands to 3 MB. Decompression
    # stops at the announced size, so the check fails and nothing large is written.
    data = _lie_about_sizes(build(("bomb.sql", b"x" * 3_000_000)), 10)
    error = refused(tmp_path, data)
    assert error.code == "ARCHIVE_INVALID"


def test_a_header_that_announces_a_huge_file_is_refused_without_decompressing(
    tmp_path: Path,
) -> None:
    data = _lie_about_sizes(build(("bomb.sql", SQL)), 0xFFFF_FFF0)
    error = refused(tmp_path, data)
    assert error.details["limit"] == "max_file_size"


@pytest.mark.parametrize("data", [b"", b"not a zip at all", b"PK\x03\x04truncated"])
def test_data_that_is_not_an_archive(tmp_path: Path, data: bytes) -> None:
    assert refused(tmp_path, data).code == "ARCHIVE_INVALID"


def test_a_truncated_archive(tmp_path: Path) -> None:
    data = build(("load.sql", SQL * 1000))
    assert refused(tmp_path, data[:200] + data[-22:]).code == "ARCHIVE_INVALID"


def test_extraction_stays_in_its_folder_even_if_a_name_check_is_missed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Second line of defense: the resolved destination must be inside the target.
    monkeypatch.setattr(archives, "_checked_name", lambda info: "../escaped.sql")
    path = write(tmp_path, build(("load.sql", SQL)))
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(ArchiveInvalidError, match="leaves the extraction folder"):
        extract_archive(path, target, LIMITS)
    assert not (tmp_path / "escaped.sql").exists()


def test_extraction_never_overwrites(tmp_path: Path) -> None:
    path = write(tmp_path, build(("load.sql", SQL)))
    target = tmp_path / "out"
    target.mkdir()
    (target / "load.sql").write_bytes(b"already here")
    with pytest.raises(FileExistsError):
        extract_archive(path, target, LIMITS)
    assert (target / "load.sql").read_bytes() == b"already here"
