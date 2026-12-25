"""Command-line interface: ``ivotrace scan | impact | export | coverage | serve | db``.

Exit codes:

* ``0``: success.
* ``1``: usage error (invalid arguments, unknown path, table or column,
  missing server extra, refused server address).
* ``2``: analysis error (invalid lineage or catalog file, unreadable sources,
  or the ``--fail-on`` threshold of ``scan`` was reached), or the server
  cannot start (instance in use, database unreachable or too new).

The server commands import the server packages only when they run, so the
other commands work without the ``server`` extra.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from ivotrace import __version__
from ivotrace.graph.model import ProvenanceGraph, Severity

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_ANALYSIS = 2

if TYPE_CHECKING:
    from ivotrace.server.settings import ServerSettings

log = logging.getLogger("ivotrace")


class UsageError(Exception):
    """Invalid command-line usage (exit code 1)."""


class AnalysisError(Exception):
    """The analysis could not be completed (exit code 2)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def _common(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    group.add_argument("-v", "--verbose", action="store_true", help="print progress details")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="ivotrace",
        description=(
            "IvoTrace: column-level data lineage from your code, without touching production."
        ),
    )
    parser.add_argument("--version", action="version", version=f"ivotrace {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", parser_class=_Parser)

    scan = sub.add_parser("scan", help="analyze SQL files and build the lineage graph")
    scan.add_argument("path", type=Path, help="file or folder to analyze (folders are recursive)")
    scan.add_argument(
        "--dialect",
        help="SQL dialect: ansi (default), postgres, oracle, tsql, duckdb, snowflake, bigquery",
    )
    scan.add_argument(
        "--schema",
        type=Path,
        metavar="FILE",
        help="schema catalog (YAML or JSON) to resolve SELECT * and unqualified columns",
    )
    scan.add_argument(
        "-o",
        "--output",
        type=Path,
        action="append",
        default=[],
        metavar="FILE",
        help="write the graph to FILE; .json or .html (repeatable). Default: JSON on stdout",
    )
    scan.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="GLOB",
        help="only analyze matching files (repeatable)",
    )
    scan.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="skip matching files (repeatable)",
    )
    scan.add_argument("--namespace", help="system part of dataset ids (default: the dialect)")
    scan.add_argument("--default-schema", metavar="NAME", help="schema of unqualified table names")
    scan.add_argument(
        "--encoding", help="force the encoding of source files (default: UTF-8, then cp1252)"
    )
    scan.add_argument(
        "--timestamp",
        action="store_true",
        help="record the current time in the metadata (output no longer reproducible)",
    )
    scan.add_argument(
        "--fail-on",
        choices=["never", "error", "warning"],
        default="never",
        help="exit with code 2 if coverage has entries of this severity or worse",
    )
    _common(scan)

    impact = sub.add_parser("impact", help="what a table or column affects, or depends on")
    impact.add_argument("lineage", type=Path, help="lineage.json produced by 'ivotrace scan'")
    target = impact.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--table", metavar="TABLE", help="table name (e.g. sales.orders) or dataset id"
    )
    target.add_argument(
        "--column", metavar="TABLE.COLUMN", help="column (e.g. sales.orders.amount) or column id"
    )
    impact.add_argument("--direction", choices=["downstream", "upstream"], default="downstream")
    impact.add_argument("--depth", type=int, metavar="N", help="maximum number of hops")
    impact.add_argument("--format", choices=["text", "json"], default="text")
    impact.add_argument(
        "--all", action="store_true", help="also show intermediate nodes (CTEs, query results)"
    )
    _common(impact)

    export = sub.add_parser("export", help="convert a lineage graph to another format")
    export.add_argument("lineage", type=Path, help="lineage.json produced by 'ivotrace scan'")
    export.add_argument("--format", choices=["openlineage", "html", "json"], required=True)
    export.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        metavar="FILE",
        help="output file (.jsonl/.ndjson writes one OpenLineage event per line)",
    )
    export.add_argument("--producer", help="OpenLineage producer URI")
    export.add_argument("--job-namespace", default="ivotrace", help="OpenLineage job namespace")
    export.add_argument(
        "--dataset-namespace",
        action="append",
        default=[],
        metavar="SYSTEM=NAMESPACE",
        help="OpenLineage namespace of a system, e.g. oracle=oracle://db.example:1521 (repeatable)",
    )
    export.add_argument(
        "--event-time", help="OpenLineage eventTime (default: metadata.generated_at, else now)"
    )
    _common(export)

    coverage = sub.add_parser("coverage", help="report what could not be analyzed")
    coverage.add_argument("lineage", type=Path, help="lineage.json produced by 'ivotrace scan'")
    coverage.add_argument("--format", choices=["text", "json"], default="text")
    coverage.add_argument("--min-severity", choices=["info", "warning", "error"], default="info")
    _common(coverage)

    serve = sub.add_parser(
        "serve",
        help="start the server (needs the server extra)",
        description=(
            "Start the IvoTrace server and its REST API. Pending database migrations are "
            "applied first. Experimental: there is no authentication yet."
        ),
    )
    _instance_options(serve)
    serve.add_argument("--host", help="address to listen on (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, help="TCP port (default: 8000)")
    serve.add_argument(
        "--unsafe-no-auth",
        action="store_true",
        default=None,
        help="allow a non-local --host although the server has no authentication",
    )
    serve.add_argument(
        "--reload", action="store_true", help="restart when the code changes (development)"
    )
    _common(serve)

    db = sub.add_parser("db", help="manage the server database (needs the server extra)")
    db_sub = db.add_subparsers(
        dest="db_command", metavar="<command>", required=True, parser_class=_Parser
    )
    upgrade = db_sub.add_parser("upgrade", help="apply pending database migrations")
    _instance_options(upgrade)
    _common(upgrade)
    return parser


def _instance_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data-dir",
        type=Path,
        metavar="DIR",
        help="instance directory (default: $IVOTRACE_DATA_DIR, else ~/.ivotrace)",
    )


def _configure_logging(args: argparse.Namespace) -> None:
    level = logging.WARNING
    if getattr(args, "quiet", False):
        level = logging.ERROR
    elif getattr(args, "verbose", False):
        level = logging.DEBUG
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.handlers[:] = [handler]
    log.setLevel(level)
    log.propagate = False


def _info(args: argparse.Namespace, message: str) -> None:
    if not getattr(args, "quiet", False):
        print(message, file=sys.stderr)


def _read_lineage(path: Path) -> ProvenanceGraph:
    from ivotrace.graph.serialize import GraphFormatError, read_graph

    if not path.exists():
        raise UsageError(
            f"lineage file not found: {path} (create it with 'ivotrace scan <path> -o {path}')"
        )
    try:
        return read_graph(path)
    except GraphFormatError as exc:
        raise AnalysisError(str(exc)) from exc


def _write_text(path: Path, text: str) -> None:
    try:
        if path.parent and not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    except OSError as exc:
        raise AnalysisError(f"cannot write {path}: {exc.strerror or exc}") from exc


def _render(graph: ProvenanceGraph, fmt: str) -> str:
    if fmt == "json":
        from ivotrace.graph.serialize import dumps

        return dumps(graph)
    if fmt == "html":
        from ivotrace.export.html import render_html

        return render_html(graph)
    raise UsageError(f"unsupported format: {fmt}")


def _output_format(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix in {".html", ".htm"}:
        return "html"
    raise UsageError(f"cannot tell the format of {path}: use a .json or .html extension")


def cmd_scan(args: argparse.Namespace) -> int:
    from ivotrace.analysis.coverage import summarize
    from ivotrace.parsers.sql.dialects import UnknownDialectError, canonical_dialect
    from ivotrace.resolve.catalog import CatalogError
    from ivotrace.scanner import ScanError, ScanOptions, scan

    formats = [(path, _output_format(path)) for path in args.output]
    if not args.path.exists():
        raise UsageError(f"path not found: {args.path}")
    if args.schema is not None and not args.schema.exists():
        raise UsageError(f"schema catalog not found: {args.schema}")
    try:
        dialect = canonical_dialect(args.dialect) if args.dialect else None
    except UnknownDialectError as exc:
        raise UsageError(str(exc)) from exc
    options = ScanOptions(
        dialect=dialect,
        schema_path=args.schema,
        include=args.include,
        exclude=args.exclude,
        namespace=args.namespace,
        encoding=args.encoding,
        parser_options={"default_schema": args.default_schema} if args.default_schema else {},
        timestamp=args.timestamp,
    )
    try:
        graph = scan(args.path, options, progress=log.debug)
    except CatalogError as exc:
        raise AnalysisError(str(exc)) from exc
    except ScanError as exc:
        raise UsageError(str(exc)) from exc
    if not graph.metadata.files:
        raise UsageError(
            f"no SQL file found in {args.path} (patterns: *.sql, *.ddl, *.dml; see --include)"
        )

    for path, fmt in formats:
        _write_text(path, _render(graph, fmt))
    if not formats:
        sys.stdout.write(_render(graph, "json"))

    summary = summarize(graph)
    _info(
        args,
        f"Scanned {summary.files} file(s), {summary.statements} statement(s): "
        f"{len(graph.datasets)} datasets, {len(graph.edges)} edges. "
        f"Coverage {summary.percent}% "
        f"({summary.by_severity.get('warning', 0)} warning(s), "
        f"{summary.by_severity.get('error', 0)} error(s)).",
    )
    for path, _ in formats:
        _info(args, f"Wrote {path}")
    if summary.partial or summary.failed:
        _info(args, "Run 'ivotrace coverage <lineage.json>' for details on what was not analyzed.")

    threshold = {"error": {Severity.ERROR}, "warning": {Severity.ERROR, Severity.WARNING}}.get(
        args.fail_on
    )
    if threshold and any(e.severity in threshold for e in graph.coverage):
        log.error("coverage has %s entries or worse (--fail-on %s)", args.fail_on, args.fail_on)
        return EXIT_ANALYSIS
    return EXIT_OK


def cmd_impact(args: argparse.Namespace) -> int:
    from ivotrace.analysis.impact import (
        Direction,
        ImpactLookupError,
        LineageIndex,
        format_text,
        impact,
    )

    if args.depth is not None and args.depth < 1:
        raise UsageError("--depth must be at least 1")
    graph = _read_lineage(args.lineage)
    index = LineageIndex(graph)
    try:
        if args.column:
            start = index.find_column(args.column)
        else:
            start = [c for d in index.dataset_ids(args.table) for c in index.columns_of(d)]
            if not start:
                raise ImpactLookupError(f"table '{args.table}' has no known column in the graph")
    except ImpactLookupError as exc:
        raise UsageError(str(exc)) from exc
    result = impact(index, start, Direction(args.direction), args.depth)
    if args.format == "json":
        sys.stdout.write(
            json.dumps(result.to_dict(index), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )
    else:
        sys.stdout.write(format_text(result, index, show_intermediate=args.all))
    return EXIT_OK


def cmd_export(args: argparse.Namespace) -> int:
    graph = _read_lineage(args.lineage)
    if args.format == "openlineage":
        from ivotrace.export.openlineage import DEFAULT_PRODUCER, dumps_events, to_events

        namespaces: dict[str, str] = {}
        for item in args.dataset_namespace:
            system, sep, namespace = item.partition("=")
            if not sep or not system or not namespace:
                raise UsageError(f"--dataset-namespace expects SYSTEM=NAMESPACE, got '{item}'")
            namespaces[system] = namespace
        events = to_events(
            graph,
            producer=args.producer or DEFAULT_PRODUCER,
            job_namespace=args.job_namespace,
            dataset_namespaces=namespaces,
            event_time=args.event_time,
        )
        lines = args.output.suffix.lower() in {".jsonl", ".ndjson"}
        _write_text(args.output, dumps_events(events, lines=lines))
        _info(args, f"Wrote {len(events)} OpenLineage event(s) to {args.output}")
        return EXIT_OK
    _write_text(args.output, _render(graph, args.format))
    _info(args, f"Wrote {args.output}")
    return EXIT_OK


def cmd_coverage(args: argparse.Namespace) -> int:
    from ivotrace.analysis.coverage import format_text, summarize

    graph = _read_lineage(args.lineage)
    if args.format == "json":
        payload = {
            "summary": summarize(graph).to_dict(),
            "entries": [e.model_dump(mode="json") for e in graph.coverage],
        }
        sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(format_text(graph, min_severity=Severity(args.min_severity)))
    return EXIT_OK


def _server_settings(args: argparse.Namespace) -> ServerSettings:
    from ivotrace.server import SERVER_EXTRA_HINT, missing_server_modules

    missing = missing_server_modules()
    if missing:
        raise UsageError(f"{SERVER_EXTRA_HINT} (missing: {', '.join(missing)})")
    from ivotrace.server.settings import SettingsError, load_settings

    try:
        return load_settings(
            data_dir=args.data_dir,
            host=getattr(args, "host", None),
            port=getattr(args, "port", None),
            unsafe_no_auth=getattr(args, "unsafe_no_auth", None),
        )
    except SettingsError as exc:
        raise UsageError(str(exc)) from exc


def cmd_serve(args: argparse.Namespace) -> int:
    settings = _server_settings(args)
    from ivotrace.server.runner import (
        ServerStartError,
        UnsafeHostError,
        banner,
        check_host,
        prepare_instance,
        run_server,
    )

    try:
        warning = check_host(settings)
    except UnsafeHostError as exc:
        raise UsageError(str(exc)) from exc
    if warning:
        print(warning, file=sys.stderr)
    try:
        prepare_instance(settings)
    except ServerStartError as exc:
        raise AnalysisError(str(exc)) from exc
    _info(args, banner(settings))
    level = "warning" if args.quiet else "debug" if args.verbose else "info"
    run_server(settings, reload=args.reload, log_level=level)
    return EXIT_OK


def cmd_db(args: argparse.Namespace) -> int:
    settings = _server_settings(args)
    from ivotrace.server.runner import ServerStartError, prepare_instance

    try:
        state = prepare_instance(settings)
    except ServerStartError as exc:
        raise AnalysisError(str(exc)) from exc
    _info(args, f"database {settings.display_database_url} is at schema revision {state.current}")
    return EXIT_OK


_COMMANDS = {
    "scan": cmd_scan,
    "impact": cmd_impact,
    "export": cmd_export,
    "coverage": cmd_coverage,
    "serve": cmd_serve,
    "db": cmd_db,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the ``ivotrace`` command."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    _configure_logging(args)
    try:
        return _COMMANDS[args.command](args)
    except UsageError as exc:
        print(f"ivotrace {args.command}: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except AnalysisError as exc:
        print(f"ivotrace {args.command}: error: {exc}", file=sys.stderr)
        return EXIT_ANALYSIS
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
