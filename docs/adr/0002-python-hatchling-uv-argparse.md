# 0002. Python, hatchling, uv and argparse

- Status: accepted
- Date: 2026-12-25

## Context

The engine must parse many SQL dialects, run on Windows and Linux, install in
one command on locked-down corporate machines, and be easy to extend by data
engineers, who mostly know Python. The best available multi-dialect SQL parser,
[sqlglot](https://github.com/tobymao/sqlglot), is a Python library.

## Decision

- **Python 3.11 or later**, fully type-hinted and checked with `mypy --strict`.
  Pydantic v2 for public data models, dataclasses for internal structures.
- **hatchling** as the build backend: standard `pyproject.toml`, no build
  script, the version read from `src/ivotrace/__init__.py`.
- **uv** for the development environment and the lock file (`uv.lock`), with
  `uv build` for packaging. Users can still install with plain `pip`.
- **argparse** from the standard library for the CLI, rather than Click or
  Typer, to keep core dependencies minimal.
- Core runtime dependencies are limited to `sqlglot`, `pydantic`, `jinja2` and
  `pyyaml`; anything else goes into an optional extra.

## Consequences

- One package and one command (`ivotrace`), installable from PyPI or from a
  wheel copied to an offline machine.
- The CLI code is somewhat more verbose than with a CLI framework, and help
  formatting is limited to what argparse offers.
- Adding a runtime dependency to the core needs an explicit decision.
- Parsers for other languages must be written in Python, or wrapped by a Python
  plugin.
