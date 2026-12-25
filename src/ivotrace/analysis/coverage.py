"""Coverage report: what could and could not be analyzed."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ivotrace.graph.model import CoverageEntry, ProvenanceGraph, Severity

IGNORED_CODES = frozenset({"STATEMENT_IGNORED"})
"""Codes of statements that carry no lineage: they are neither complete nor partial."""

_RANK = {Severity.INFO: 0, Severity.WARNING: 1, Severity.ERROR: 2}


@dataclass
class CoverageSummary:
    """Statement-level coverage of a graph."""

    files: int = 0
    statements: int = 0
    complete: int = 0
    partial: int = 0
    failed: int = 0
    ignored: int = 0
    by_severity: dict[str, int] = field(default_factory=dict)
    by_code: dict[str, int] = field(default_factory=dict)

    @property
    def analyzable(self) -> int:
        return self.statements - self.ignored

    @property
    def percent(self) -> float:
        """Share of analyzable statements whose lineage is complete (100.0 when there are none)."""
        if self.analyzable <= 0:
            return 100.0
        return round(100.0 * self.complete / self.analyzable, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "statements": self.statements,
            "complete": self.complete,
            "partial": self.partial,
            "failed": self.failed,
            "ignored": self.ignored,
            "percent_complete": self.percent,
            "by_severity": dict(sorted(self.by_severity.items())),
            "by_code": dict(sorted(self.by_code.items())),
        }


def summarize(graph: ProvenanceGraph) -> CoverageSummary:
    """Classify every statement as complete, partial (warnings), failed (errors) or ignored."""
    worst: dict[tuple[str, int], Severity] = {}
    ignored: set[tuple[str, int]] = set()
    failed_files: set[str] = set()
    for entry in graph.coverage:
        loc = entry.location
        if loc is None:
            continue
        if loc.statement_index is None:
            if entry.severity is Severity.ERROR:
                failed_files.add(loc.file)
            continue
        key = (loc.file, loc.statement_index)
        if entry.code in IGNORED_CODES:
            ignored.add(key)
            continue
        if key not in worst or _RANK[entry.severity] > _RANK[worst[key]]:
            worst[key] = entry.severity

    summary = CoverageSummary(files=len(graph.metadata.files))
    for info in graph.metadata.files:
        for index in range(info.statements):
            key = (info.path, index)
            summary.statements += 1
            severity = worst.get(key)
            if info.path in failed_files or severity is Severity.ERROR:
                summary.failed += 1
            elif severity is Severity.WARNING:
                summary.partial += 1
            elif key in ignored:
                summary.ignored += 1
            else:
                summary.complete += 1
    summary.by_severity = dict(Counter(e.severity.value for e in graph.coverage))
    summary.by_code = dict(Counter(e.code for e in graph.coverage))
    return summary


def format_entry(entry: CoverageEntry) -> str:
    loc = entry.location
    where = f"{loc.file}:{loc.start_line}" if loc else "-"
    return f"{where}  {entry.severity.value.upper():7}  {entry.code}  {entry.message}"


def format_text(graph: ProvenanceGraph, *, min_severity: Severity = Severity.INFO) -> str:
    """Human-readable coverage report."""
    summary = summarize(graph)
    lines = [
        f"Coverage: {summary.percent}% of analyzable statements fully analyzed",
        f"  files: {summary.files}  statements: {summary.statements}  "
        f"complete: {summary.complete}  partial: {summary.partial}  "
        f"failed: {summary.failed}  ignored: {summary.ignored}",
    ]
    entries = [e for e in graph.coverage if _RANK[e.severity] >= _RANK[min_severity]]
    if entries:
        lines.append("")
        for severity in (Severity.ERROR, Severity.WARNING, Severity.INFO):
            selected = [e for e in entries if e.severity is severity]
            if not selected:
                continue
            lines.append(f"{severity.value.upper()} ({len(selected)})")
            lines.extend(f"  {format_entry(e)}" for e in selected)
    return "\n".join(lines) + "\n"
