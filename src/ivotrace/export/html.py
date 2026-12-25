"""Self-contained interactive HTML report (one file, no network access)."""

from __future__ import annotations

import json
from importlib.resources import files

from jinja2 import Environment, select_autoescape

from ivotrace import __version__
from ivotrace.analysis.coverage import summarize
from ivotrace.graph.model import ProvenanceGraph
from ivotrace.graph.serialize import dumps


def _asset(name: str) -> str:
    return files("ivotrace.export").joinpath("templates", name).read_text(encoding="utf-8")


def _script_safe(text: str) -> str:
    """Make JSON safe to embed in a ``<script>`` element."""
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_html(graph: ProvenanceGraph, *, title: str | None = None) -> str:
    """Render ``graph`` as a standalone HTML page."""
    summary = summarize(graph)
    payload = {"graph": json.loads(dumps(graph)), "summary": summary.to_dict()}
    data = _script_safe(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    )
    files_count = len(graph.metadata.files)
    commit = graph.metadata.source_commit
    parts = [
        f"{files_count} file{'s' if files_count != 1 else ''}",
        f"{summary.statements} statements",
        f"{summary.percent}% fully analyzed",
    ]
    if commit:
        parts.append(f"commit {commit[:10]}{' (modified)' if graph.metadata.source_dirty else ''}")
    env = Environment(autoescape=select_autoescape(default=True, default_for_string=True))
    template = env.from_string(_asset("report.html.j2"))
    return template.render(
        title=title
        or (graph.metadata.files[0].path if files_count == 1 else f"{files_count} files"),
        subtitle=", ".join(parts),
        version=__version__,
        css=_asset("report.css"),
        js=_asset("report.js"),
        data=data,
    )
