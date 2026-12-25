"""Discovery of parser plugins through entry points."""

from __future__ import annotations

import fnmatch
import logging
from importlib.metadata import entry_points

from ivotrace.parsers.base import Parser

ENTRY_POINT_GROUP = "ivotrace.parsers"

log = logging.getLogger(__name__)


class ParserLoadError(RuntimeError):
    """Raised when a registered parser plugin cannot be loaded."""


def _builtin_parsers() -> dict[str, Parser]:
    from ivotrace.parsers.sql import SqlParser

    parser = SqlParser()
    return {parser.name: parser}


def load_parsers() -> dict[str, Parser]:
    """Return the available parsers by name: built-in ones, then entry point plugins.

    A plugin that fails to load is skipped with a warning; it never breaks the scan.
    """
    parsers = _builtin_parsers()
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        if ep.name in parsers and ep.value.startswith("ivotrace."):
            continue
        try:
            factory = ep.load()
            parser = factory() if isinstance(factory, type) else factory
        except Exception as exc:  # a broken plugin must not break IvoTrace
            log.warning("cannot load parser plugin %r (%s): %s", ep.name, ep.value, exc)
            continue
        if not isinstance(parser, Parser):
            log.warning("parser plugin %r does not implement the Parser interface", ep.name)
            continue
        parsers[parser.name] = parser
    return parsers


def parser_for(file_name: str, parsers: dict[str, Parser]) -> Parser | None:
    """Return the first parser (by name) whose patterns match ``file_name``."""
    lowered = file_name.lower()
    for name in sorted(parsers):
        parser = parsers[name]
        if any(fnmatch.fnmatchcase(lowered, p.lower()) for p in parser.file_patterns):
            return parser
    return None
