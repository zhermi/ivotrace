"""Scan files or folders and build the provenance graph.

The scanner is parser-agnostic: it finds files, decodes them, hands them to
the matching parser plugin and merges the fragments. Cross-file lineage (a view
created in ``a.sql`` and read in ``b.sql``) is resolved by iterating until the
schemas defined by the files no longer change.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ivotrace import __version__
from ivotrace.graph.fragment import GraphFragment, merge_fragments
from ivotrace.graph.ids import sha256_hex
from ivotrace.graph.model import (
    CoverageEntry,
    FileInfo,
    Metadata,
    ProvenanceGraph,
    Severity,
    SourceLocation,
)
from ivotrace.parsers.base import ParseContext, Parser, ParseResult
from ivotrace.parsers.registry import load_parsers, parser_for
from ivotrace.resolve.catalog import RawCatalog, TableSchema, load_catalog_file

MAX_RESOLUTION_PASSES = 6
DEFAULT_EXCLUDES = (".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__")


class ScanError(RuntimeError):
    """Raised when a scan cannot start (missing path, invalid catalog...)."""


@dataclass
class ScanOptions:
    """Options of a scan; mirrors ``ivotrace scan`` arguments."""

    dialect: str | None = None
    schema_path: Path | None = None
    include: Sequence[str] = ()
    exclude: Sequence[str] = ()
    namespace: str | None = None
    encoding: str | None = None
    parser_options: Mapping[str, Any] = field(default_factory=dict)
    timestamp: bool = False
    """Record the current time in ``metadata.generated_at`` (output no longer reproducible)."""
    detect_git_revision: bool = True
    """Run ``git`` in the scanned folder to record its commit in ``metadata.source_commit``.

    Turn it off for code that is not trusted (the server's uploaded archives):
    a hostile ``.git/config`` can make ``git status`` run a command.
    """


@dataclass
class _SourceFile:
    path: Path
    relative: str
    data: bytes
    text: str
    encoding: str
    parser: Parser
    decode_note: str | None = None


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _matches(relative: str, patterns: Sequence[str]) -> bool:
    name = relative.rsplit("/", 1)[-1]
    return any(
        fnmatch.fnmatchcase(relative.lower(), p.lower())
        or fnmatch.fnmatchcase(name.lower(), p.lower())
        for p in patterns
    )


def discover(
    target: Path,
    parsers: Mapping[str, Parser],
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
) -> tuple[Path, list[tuple[Path, Parser]]]:
    """Return the scan root and the files to analyze with their parser, sorted by path."""
    if not target.exists():
        raise ScanError(f"path not found: {target}")
    if target.is_file():
        root = target.parent
        candidates = [target]
    else:
        root = target
        candidates = []
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_EXCLUDES)
            candidates.extend(Path(dirpath) / f for f in sorted(filenames))
    files: list[tuple[Path, Parser]] = []
    for path in candidates:
        relative = _relative(path, root)
        if exclude and _matches(relative, exclude):
            continue
        if include and not _matches(relative, include):
            continue
        parser = parser_for(path.name, dict(parsers))
        if parser is None:
            if target.is_file():
                raise ScanError(
                    f"no parser handles {path.name}; supported patterns: "
                    + ", ".join(sorted({p for pr in parsers.values() for p in pr.file_patterns}))
                )
            continue
        files.append((path, parser))
    files.sort(key=lambda item: _relative(item[0], root))
    return root, files


def decode(data: bytes, encoding: str | None = None) -> tuple[str, str, str | None]:
    """Decode bytes; return ``(text, encoding, note)``. Never fails.

    UTF-8 (with or without BOM) is tried first, then Windows-1252, then Latin-1
    (which accepts any byte). Line endings are normalized to ``\\n``.
    """
    if encoding:
        try:
            text = data.decode(encoding)
            return text.replace("\r\n", "\n").replace("\r", "\n"), encoding, None
        except (UnicodeDecodeError, LookupError) as exc:
            note = f"cannot decode as {encoding} ({exc}); "
    else:
        note = ""
    for candidate in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(candidate)
        except UnicodeDecodeError:
            continue
        name = "utf-8" if candidate == "utf-8-sig" else candidate
        message = None
        if name != "utf-8" or note:
            message = f"{note}file is not valid UTF-8; decoded as {name}"
        return text.replace("\r\n", "\n").replace("\r", "\n"), name, message
    raise AssertionError("latin-1 decoding cannot fail")  # pragma: no cover


def _git(root: Path, *args: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() if completed.returncode == 0 else None


def source_revision(root: Path) -> tuple[str | None, bool | None]:
    """Return the Git commit of ``root`` and whether its working tree is dirty."""
    commit = _git(root, "rev-parse", "HEAD")
    if commit is None:
        return None, None
    status = _git(root, "status", "--porcelain", "--", ".")
    return commit, (bool(status) if status is not None else None)


def _timestamp(requested: bool) -> str | None:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch and epoch.strip().isdigit():
        return datetime.fromtimestamp(int(epoch), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if requested:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def _definitions_key(definitions: Mapping[str, TableSchema]) -> tuple[Any, ...]:
    return tuple(sorted((k, v.columns) for k, v in definitions.items()))


def scan(
    target: Path,
    options: ScanOptions | None = None,
    *,
    parsers: Mapping[str, Parser] | None = None,
    progress: Callable[[str], None] | None = None,
) -> ProvenanceGraph:
    """Analyze ``target`` (a file or a folder) and return its provenance graph."""
    options = options or ScanOptions()
    parsers = dict(parsers) if parsers is not None else load_parsers()
    catalog: RawCatalog | None = None
    catalog_sha: str | None = None
    if options.schema_path is not None:
        catalog = load_catalog_file(options.schema_path)
        catalog_sha = sha256_hex(options.schema_path.read_bytes())

    root, found = discover(target, parsers, options.include, options.exclude)
    sources: list[_SourceFile] = []
    for path, parser in found:
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ScanError(f"cannot read {path}: {exc.strerror or exc}") from exc
        text, encoding, note = decode(data, options.encoding)
        sources.append(_SourceFile(path, _relative(path, root), data, text, encoding, parser, note))

    definitions: dict[str, TableSchema] = {}
    results: dict[str, ParseResult] = {}
    for iteration in range(MAX_RESOLUTION_PASSES):
        if progress:
            progress(f"resolution pass {iteration + 1}: {len(sources)} file(s)")
        results = {}
        for source in sources:
            context = ParseContext(
                relative_path=source.relative,
                dialect=options.dialect,
                catalog=catalog,
                definitions=definitions,
                namespace=options.namespace,
                options=options.parser_options,
            )
            results[source.relative] = _safe_parse(source, context)
        new_definitions: dict[str, TableSchema] = {}
        for relative in sorted(results):
            for table in results[relative].definitions:
                new_definitions.setdefault(table.dataset_id, table)
        if _definitions_key(new_definitions) == _definitions_key(definitions):
            break
        definitions = new_definitions

    fragments: list[GraphFragment] = []
    files: list[FileInfo] = []
    dialects: set[str] = set()
    for source in sources:
        result = results[source.relative]
        fragments.append(result)
        if source.decode_note:
            fragments.append(
                GraphFragment(
                    coverage=[
                        CoverageEntry(
                            code="ENCODING_FALLBACK",
                            severity=Severity.INFO,
                            message=f"{source.decode_note}; pass --encoding to force one.",
                            location=SourceLocation(file=source.relative, start_line=1, end_line=1),
                        )
                    ]
                )
            )
        if result.dialect:
            dialects.add(result.dialect)
        files.append(
            FileInfo(
                path=source.relative,
                sha256=sha256_hex(source.data),
                size=len(source.data),
                parser=source.parser.name,
                dialect=result.dialect,
                encoding=source.encoding,
                statements=result.statements,
            )
        )
    merged = merge_fragments(fragments)
    commit, dirty = source_revision(root) if options.detect_git_revision else (None, None)
    metadata = Metadata(
        ivotrace_version=__version__,
        generated_at=_timestamp(options.timestamp),
        source_commit=commit,
        source_dirty=dirty,
        dialect=sorted(dialects)[0] if len(dialects) == 1 else None,
        catalog_sha256=catalog_sha,
        files=files,
    )
    return ProvenanceGraph(
        metadata=metadata,
        datasets=merged.datasets,
        transformations=merged.transformations,
        edges=merged.edges,
        coverage=merged.coverage,
    )


def _safe_parse(source: _SourceFile, context: ParseContext) -> ParseResult:
    """Run a parser; a crashing plugin yields a coverage error instead of aborting the scan."""
    try:
        return source.parser.parse(source.path, source.text, context)
    except Exception as exc:
        return ParseResult(
            coverage=[
                CoverageEntry(
                    code="PARSER_CRASHED",
                    severity=Severity.ERROR,
                    message=f"Parser '{source.parser.name}' failed on this file "
                    f"({type(exc).__name__}: {exc}). Please report it.",
                    location=SourceLocation(file=source.relative, start_line=1, end_line=1),
                    parser=source.parser.name,
                )
            ]
        )
