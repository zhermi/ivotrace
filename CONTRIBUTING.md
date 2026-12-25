# Contributing to IvoTrace

Thank you for helping. Parser plugins, corpus cases, bug reports and
documentation are all welcome. Everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md).

## Ground rules

- **English everywhere** in the repository: code, comments, identifiers,
  documentation, error messages, tests and commit messages.
- **Original work only.** Do not copy code from other projects. Ideas are fine;
  code must be written for IvoTrace.
- **No real data.** Corpus cases and tests are synthetic or fully anonymized:
  no customer code, no personal data, no secrets.
- **Never guess lineage.** When something cannot be analyzed, record an
  `unknown` edge and a coverage entry with the file and line. An incomplete but
  honest graph is better than a wrong one.
- **No network access, no telemetry** in the engine.

## Development setup

IvoTrace uses [uv](https://docs.astral.sh/uv/) and Python 3.11 or later.

```sh
git clone https://github.com/zhermi/ivotrace.git && cd ivotrace
uv sync                      # creates .venv with the dev dependencies
uv run ivotrace --version
```

The server tests run on SQLite. To run them on PostgreSQL too, as the CI does,
point `IVOTRACE_TEST_DATABASE_URL` to an empty database; each test works in a
schema of its own and drops it afterwards. For example, with Docker:

```sh
docker run -d --name ivotrace-test-pg -p 127.0.0.1:55432:5432 \
  -e POSTGRES_USER=ivotrace -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine
IVOTRACE_TEST_DATABASE_URL=postgresql+psycopg://ivotrace@127.0.0.1:55432/ivotrace uv run pytest tests/server
```

Checks to run before opening a pull request (the CI runs the same ones on
Linux and Windows, Python 3.11 to 3.13):

```sh
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
uv run python scripts/gen_schema.py --check
uv run python scripts/gen_openapi.py --check
uv run python scripts/coverage_score.py
```

Optionally, let Git run the formatter and linter on every commit:

```sh
uv tool install pre-commit
pre-commit install
```

## Project layout

```
src/ivotrace/
  graph/      provenance graph model, ids, merge, serialization, JSON Schema
  parsers/    parser plugin API and registry; sql/ is the built-in SQL parser
  resolve/    schema catalog and name resolution scopes
  analysis/   impact and coverage
  export/     OpenLineage and HTML exports
  scanner.py  file discovery, decoding and cross-file resolution
  cli.py      command-line interface
corpus/       code samples with their expected lineage
docs/         format, CLI, plugin and release documentation; adr/ architecture decisions
scripts/      corpus and schema maintenance
tests/        test suite
```

## Corpus cases

Every change to a parser comes with a corpus case. See
[docs/WRITING_A_PARSER.md](docs/WRITING_A_PARSER.md#testing-against-the-corpus).

1. Create `corpus/<language>/<case>/input/` with small, synthetic files, a
   `README.md` saying what the case checks and, if needed, a `case.json`
   (`{"dialect": "oracle", "schema": "schema.yaml"}`).
2. Generate the expected lineage: `uv run python scripts/update_corpus.py <case>`.
3. **Review `expected.json` line by line.** It is the reference: if an edge
   is wrong, fix the parser, not the file.
4. Check the score: `uv run python scripts/coverage_score.py`.

Files that must keep a legacy encoding are named `*.cp1252.sql` (Git keeps
their bytes untouched); every other file uses UTF-8 with LF line endings.

## Changing the graph format

The format is a public contract ([docs/GRAPH_FORMAT.md](docs/GRAPH_FORMAT.md)).
Update the documentation and regenerate the schema
(`uv run python scripts/gen_schema.py`) in the same pull request. Incompatible
changes require a new `format_version`.

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(sql): resolve select star through CTEs`, `fix(cli): ...`,
  `docs: ...`, `test(corpus): ...`.
- Keep commits small and focused; one logical change per commit.
- Describe in the pull request what changes for users, and add an entry to
  `CHANGELOG.md` under *Unreleased*.

## Reporting bugs

Open an issue with the IvoTrace version, the command, and a minimal SQL
sample that reproduces the problem (synthetic: rename your tables and
columns). For security issues, see [SECURITY.md](SECURITY.md) instead.

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE). The license does not grant any right to use
the IvoTrace or Ivoli names and logos.
