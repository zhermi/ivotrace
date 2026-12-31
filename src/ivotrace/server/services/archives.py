"""Uploaded ZIP archives: receive, check, store and extract them safely (ADR 0009).

An archive is untrusted. Before it is kept, every entry is checked without
extracting anything: a relative, portable name; no duplicate (also by case);
regular files and folders only; no encryption; and limits on the number of
files, the size of each file, the total size and the compression ratio.
Sizes are measured by decompressing, because headers may lie. Extraction
applies the same checks again, so an archive is never trusted because it
was accepted once.
"""

from __future__ import annotations

import hashlib
import lzma
import os
import re
import shutil
import stat
import struct
import uuid
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, BinaryIO

from ivotrace.server.services.errors import InvalidRequestError, TooLargeError
from ivotrace.server.settings import ServerSettings

CHUNK = 1024 * 1024
CENTRAL_DIRECTORY_BYTES_PER_FILE = 512
"""Budget of central directory per allowed file.

Python reads the whole central directory into memory when it opens an
archive, so its size is checked first: without this bound, a 200 MB archive
of tiny entries would cost gigabytes of memory before any other check.
"""
RATIO_FLOOR = 1024 * 1024
"""Files smaller than this are not subject to the compression ratio limit."""

_WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?$", re.I)
_FORBIDDEN_CHARACTERS = set('<>:"|?*\\') | {chr(code) for code in range(32)}
_WINDOWS_REPARSE_POINT = 0x400
_MSDOS, _UNIX = 0, 3


@dataclass(frozen=True)
class ArchiveLimits:
    """Limits applied to an uploaded archive."""

    max_upload_size: int
    max_extracted_size: int
    max_file_size: int
    max_files: int
    max_ratio: int

    @classmethod
    def from_settings(cls, settings: ServerSettings) -> ArchiveLimits:
        """The limits configured for an instance."""
        return cls(
            max_upload_size=int(settings.max_upload_size),
            max_extracted_size=int(settings.max_extracted_size),
            max_file_size=int(settings.max_file_size),
            max_files=settings.max_archive_files,
            max_ratio=settings.max_compression_ratio,
        )


@dataclass(frozen=True)
class ArchiveContents:
    """What a checked archive contains."""

    file_count: int
    extracted_size: int


class ArchiveInvalidError(InvalidRequestError):
    """The archive is not a ZIP file, or one of its entries is refused."""

    code = "ARCHIVE_INVALID"

    def __init__(self, reason: str, entry: str | None = None) -> None:
        where = f"entry {entry!r}: " if entry is not None else ""
        details = {"reason": reason} if entry is None else {"reason": reason, "entry": entry}
        super().__init__(f"the archive is refused: {where}{reason}", **details)


class ArchiveTooLargeError(TooLargeError):
    """The archive, or one of its files, exceeds a limit."""

    code = "ARCHIVE_TOO_LARGE"

    def __init__(self, limit: str, value: int, entry: str | None = None) -> None:
        where = f"entry {entry!r}: " if entry is not None else ""
        details: dict[str, object] = {"limit": limit, "value": value}
        if entry is not None:
            details["entry"] = entry
        super().__init__(f"the archive is refused: {where}{limit} is {value}", **details)


def archive_dir(data_dir: Path, source_id: str) -> Path:
    """Folder of the archives of a source in the instance directory."""
    return data_dir / "archives" / source_id


def archive_path(data_dir: Path, source_id: str, sha256: str) -> Path:
    """File of one archive of a source."""
    return archive_dir(data_dir, source_id) / f"{sha256}.zip"


def upload_dir(data_dir: Path) -> Path:
    """Folder of archives being received; emptied when the server starts."""
    return data_dir / "tmp" / "uploads"


def new_upload_file(data_dir: Path) -> Path:
    """Path of a new, not yet created, file for an archive being received."""
    folder = upload_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{uuid.uuid4().hex}.part"


class Receiver:
    """Writes an archive being received to a file, with its SHA-256 and a size limit."""

    def __init__(self, path: Path, max_size: int) -> None:
        self.path = path
        self.max_size = max_size
        self.size = 0
        self._digest = hashlib.sha256()
        self._file: BinaryIO = path.open("xb")

    def write(self, chunk: bytes) -> None:
        """Append ``chunk``; raise :class:`ArchiveTooLargeError` past the limit."""
        self.size += len(chunk)
        if self.size > self.max_size:
            raise ArchiveTooLargeError("max_upload_size", self.max_size)
        self._digest.update(chunk)
        self._file.write(chunk)

    def close(self) -> str:
        """Close the file and return the SHA-256 of what was received."""
        self._file.close()
        return self._digest.hexdigest()

    def discard(self) -> None:
        """Close and delete the file."""
        self._file.close()
        self.path.unlink(missing_ok=True)


def _central_directory_size(file: BinaryIO) -> int:
    """Size of the central directory, from the end-of-archive records (ZIP64 included)."""
    file.seek(0, os.SEEK_END)
    length = file.tell()
    tail_size = min(length, 22 + 65_535)  # end record + the longest comment
    file.seek(length - tail_size)
    tail = file.read(tail_size)
    position = tail.rfind(b"PK\x05\x06")
    if position < 0 or len(tail) - position < 22:
        raise ArchiveInvalidError("not a ZIP archive")
    size = struct.unpack_from("<I", tail, position + 12)[0]
    if size != 0xFFFFFFFF:
        return int(size)
    locator = position - 20
    if locator < 0 or tail[locator : locator + 4] != b"PK\x06\x07":
        raise ArchiveInvalidError("damaged ZIP64 end of archive")
    record_offset = struct.unpack_from("<Q", tail, locator + 8)[0]
    file.seek(record_offset)
    record = file.read(56)
    if len(record) < 56 or record[:4] != b"PK\x06\x06":
        raise ArchiveInvalidError("damaged ZIP64 end of archive")
    return int(struct.unpack_from("<Q", record, 40)[0])


def _open(file: BinaryIO, limits: ArchiveLimits) -> zipfile.ZipFile:
    budget = limits.max_files * CENTRAL_DIRECTORY_BYTES_PER_FILE
    if _central_directory_size(file) > budget:
        raise ArchiveTooLargeError("max_archive_files", limits.max_files)
    file.seek(0)
    try:
        return zipfile.ZipFile(file)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError) as exc:
        raise ArchiveInvalidError(f"damaged ZIP archive ({exc})") from None


def _checked_name(info: zipfile.ZipInfo) -> str:
    """The entry's relative path without a trailing '/'; refuse unsafe or unportable names."""
    raw = info.orig_filename
    shown = raw.replace("\x00", "\\x00")
    if "\x00" in raw or "\\" in raw:
        raise ArchiveInvalidError("backslashes and NUL characters are not allowed", shown)
    name = raw[:-1] if raw.endswith("/") else raw
    if not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ArchiveInvalidError("the path must be relative", shown)
    for part in name.split("/"):
        if part in {"", ".", ".."}:
            raise ArchiveInvalidError("the path contains an empty, '.' or '..' segment", shown)
        if _FORBIDDEN_CHARACTERS & set(part) or part.endswith((" ", ".")):
            raise ArchiveInvalidError("the path is not portable (forbidden character)", shown)
        if _WINDOWS_RESERVED.match(part):
            raise ArchiveInvalidError("the path uses a reserved Windows device name", shown)
    return name


def _check_type(info: zipfile.ZipInfo, name: str) -> None:
    if info.flag_bits & 0x1:
        raise ArchiveInvalidError("encrypted entries are not allowed", name)
    if info.create_system == _UNIX:
        # Many tools (Python's zipfile among them) write permissions without
        # a file type: only an explicit type other than file or folder is refused.
        file_type = stat.S_IFMT(info.external_attr >> 16)
        if file_type == stat.S_IFLNK:
            raise ArchiveInvalidError("symbolic links are not allowed", name)
        if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
            raise ArchiveInvalidError("special files are not allowed", name)
    elif info.create_system == _MSDOS and info.external_attr & _WINDOWS_REPARSE_POINT:
        raise ArchiveInvalidError("symbolic links are not allowed", name)


def _entries(
    archive: zipfile.ZipFile, limits: ArchiveLimits
) -> Iterator[tuple[zipfile.ZipInfo, str]]:
    """Every entry (folders included) with its checked name, in archive order.

    Names are compared case-insensitively, because the archive may be
    extracted on Windows or macOS: two entries must not land on the same path,
    and no entry may be inside a file.
    """
    names: dict[str, str] = {}
    files: set[str] = set()
    folders: set[str] = set()
    file_count = 0
    for info in archive.infolist():
        name = _checked_name(info)
        _check_type(info, name)
        key = name.casefold()
        parts = key.split("/")
        for depth in range(1, len(parts)):
            parent = "/".join(parts[:depth])
            if parent in files:
                raise ArchiveInvalidError(f"the path is inside the file {names[parent]!r}", name)
            folders.add(parent)
            names.setdefault(parent, "/".join(name.split("/")[:depth]))
        if key in files or (not info.is_dir() and key in folders):
            raise ArchiveInvalidError(f"the path collides with {names[key]!r}", name)
        names.setdefault(key, name)
        if info.is_dir():
            folders.add(key)
        else:
            files.add(key)
            file_count += 1
            if file_count > limits.max_files:
                raise ArchiveTooLargeError("max_archive_files", limits.max_files)
            if info.file_size > limits.max_file_size:
                raise ArchiveTooLargeError("max_file_size", limits.max_file_size, name)
        yield info, name


# What a damaged or unusual entry raises while it is decompressed.
_DECOMPRESSION_ERRORS = (
    zipfile.BadZipFile,
    EOFError,
    NotImplementedError,
    RuntimeError,
    ValueError,
    OSError,
    zlib.error,
    lzma.LZMAError,
)


def _copy(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    name: str,
    limits: ArchiveLimits,
    already: int,
    sink: IO[bytes] | None,
) -> int:
    """Decompress one file into ``sink`` (or nowhere) and return its real size.

    Errors of ``sink`` itself (a full disk) are not the archive's fault and
    propagate unchanged.
    """
    size = 0
    try:
        member = archive.open(info)
    except _DECOMPRESSION_ERRORS as exc:
        raise ArchiveInvalidError(f"cannot decompress ({exc})", name) from None
    with member:
        while True:
            try:
                chunk = member.read(CHUNK)
            except _DECOMPRESSION_ERRORS as exc:
                raise ArchiveInvalidError(f"cannot decompress ({exc})", name) from None
            if not chunk:
                return size
            size += len(chunk)
            if size > limits.max_file_size:
                raise ArchiveTooLargeError("max_file_size", limits.max_file_size, name)
            if already + size > limits.max_extracted_size:
                raise ArchiveTooLargeError("max_extracted_size", limits.max_extracted_size)
            if size > RATIO_FLOOR and size > limits.max_ratio * max(info.compress_size, 1):
                raise ArchiveTooLargeError("max_compression_ratio", limits.max_ratio, name)
            if sink is not None:
                sink.write(chunk)


def check_archive(path: Path, limits: ArchiveLimits) -> ArchiveContents:
    """Check every entry of the archive at ``path`` without extracting it."""
    total = files = 0
    with path.open("rb") as file, _open(file, limits) as archive:
        for info, name in _entries(archive, limits):
            if not info.is_dir():
                total += _copy(archive, info, name, limits, total, None)
                files += 1
    return ArchiveContents(file_count=files, extracted_size=total)


def extract_archive(path: Path, target: Path, limits: ArchiveLimits) -> ArchiveContents:
    """Extract the archive at ``path`` into the empty folder ``target``, checking it again.

    On error, ``target`` may hold part of the files; the caller removes it.
    """
    root = target.resolve()
    total = files = 0
    with path.open("rb") as file, _open(file, limits) as archive:
        for info, name in _entries(archive, limits):
            destination = root.joinpath(*name.split("/"))
            if not destination.resolve().is_relative_to(root):
                raise ArchiveInvalidError("the path leaves the extraction folder", name)
            if info.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            # "x" never overwrites, and never follows a link: none can exist here.
            with destination.open("xb") as sink:
                total += _copy(archive, info, name, limits, total, sink)
            files += 1
    return ArchiveContents(file_count=files, extracted_size=total)


def remove_source_archives(data_dir: Path, source_id: str) -> None:
    """Delete the archive files of a source (after its rows are deleted)."""
    shutil.rmtree(archive_dir(data_dir, source_id), ignore_errors=True)


def clear_uploads(data_dir: Path) -> None:
    """Remove archives whose reception was interrupted by a stop of the server."""
    shutil.rmtree(upload_dir(data_dir), ignore_errors=True)
