"""Parser plugin API.

A parser turns one source file into a graph fragment. Parsers are discovered
through the ``ivotrace.parsers`` entry point group (see ``docs/WRITING_A_PARSER.md``).

Contract:

* ``parse`` never raises for code it does not understand: it returns coverage
  entries instead (with file and line), and ``unknown`` edges where lineage is lost.
* ``parse`` is deterministic: the same input and context give the same result.
* ``parse`` performs no I/O besides what it is given: no network, no database.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ivotrace.graph.fragment import GraphFragment
from ivotrace.resolve.catalog import RawCatalog, TableSchema


@dataclass(frozen=True)
class ParseContext:
    """Everything a parser may use besides the file itself."""

    relative_path: str
    """Path of the file relative to the scan root, with '/' separators. Use it in locations."""
    dialect: str | None = None
    """Dialect requested by the user (e.g. 'oracle'), or ``None`` for the parser default."""
    catalog: RawCatalog | None = None
    """Raw content of the ``--schema`` file, if any. Names are not normalized yet."""
    definitions: Mapping[str, TableSchema] = field(default_factory=dict)
    """Schemas of datasets defined in the other analyzed files, keyed by dataset id."""
    namespace: str | None = None
    """Overrides the system part of dataset ids (``<namespace>://...``)."""
    options: Mapping[str, Any] = field(default_factory=dict)
    """Free-form parser options (``--option key=value`` on the command line)."""


@dataclass
class ParseResult(GraphFragment):
    """A graph fragment plus what the scanner needs to chain files together."""

    statements: int = 0
    """Number of statements (or equivalent units) found in the file."""
    definitions: list[TableSchema] = field(default_factory=list)
    """Datasets this file defines with a complete column list, for cross-file resolution."""
    dialect: str | None = None
    """Dialect actually used."""


@runtime_checkable
class Parser(Protocol):
    """Interface of a parser plugin."""

    name: str
    """Unique short name, e.g. 'sql'."""
    file_patterns: list[str]
    """Glob patterns of the file names it handles, e.g. ``['*.sql']``."""

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        """Analyze ``text`` (the decoded content of ``path``)."""
        ...
