"""Pathological parsers for the scan process tests: they loop, allocate or crash.

Scan jobs load them by name (``tests.server.fake_parsers:looping``) in the
scan process, which inherits the test run's import path.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from ivotrace.parsers.base import ParseContext, ParseResult


class _Parser:
    name = "sql"

    def __init__(self) -> None:
        self.file_patterns = ["*.sql"]

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        raise NotImplementedError


class _Looping(_Parser):
    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        while True:
            time.sleep(0.01)


class _Allocating(_Parser):
    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        hoard = []
        while True:
            hoard.append(bytearray(20 * 1024 * 1024))  # touched pages count in resident memory
            for chunk in hoard[-1:]:
                chunk[::4096] = b"x" * len(chunk[::4096])
            time.sleep(0.05)


class _Exiting(_Parser):
    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        os._exit(3)


def looping() -> dict[str, _Parser]:
    return {"sql": _Looping()}


def allocating() -> dict[str, _Parser]:
    return {"sql": _Allocating()}


def exiting() -> dict[str, _Parser]:
    return {"sql": _Exiting()}
