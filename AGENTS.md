# IvoTrace: instructions for coding agents

IvoTrace is an open-source data provenance engine by Ivoli: it reads data code
(SQL today; PL/SQL, SAS and more later), rebuilds column-level lineage without
touching production systems, and turns it into proof (impact analysis,
coverage, OpenLineage, audit evidence). Read `README.md` for the product vision.

These rules apply to every change. Task-specific guidance lives in the skills
listed at the end; read the matching skill before starting a task.

## Non-negotiable rules

1. **English everywhere in the repository**: code, comments, identifiers, docs,
   error messages, tests, commit messages. Reply to the user in their language.
   The only exception is `planning/` (private, Git-ignored, French).
2. **Original work only.** Never copy code from other projects (Duckpad
   included). Ideas are fine; code is written for IvoTrace.
3. **Never guess lineage.** Unsupported constructs produce an `unknown` edge
   and a coverage entry with file and line. Parsers never raise on code they do
   not understand. An incomplete but honest graph beats a wrong one.
4. **Deterministic output.** The same input always gives byte-identical JSON.
   No timestamps, random ids, hash-seed or dict-order dependence in outputs.
5. **No network, no telemetry** in the engine. Optional features that call out
   (LLM providers, connectors, OpenLineage push) are off by default and
   configured explicitly by an administrator.
6. **No real data** in the repository: corpus and tests are synthetic or fully
   anonymized. No secrets, ever.
7. **The graph format is a public contract** (`docs/GRAPH_FORMAT.md`). Keep it
   backward compatible or bump `FORMAT_VERSION`; regenerate the schema.
8. **Ask before** pushing, tagging, publishing a release, deleting files you
   did not create, or adding a runtime dependency to the core.

## Commands

```sh
uv sync                                   # install dev environment
uv run ruff format .                      # format
uv run ruff check .                       # lint
uv run mypy                               # strict type check
uv run pytest                             # tests
uv run python scripts/gen_schema.py --check   # graph JSON Schema up to date
uv run python scripts/gen_openapi.py --check  # REST API contract up to date
uv run python scripts/coverage_score.py       # corpus score per dialect
uv run ivotrace scan corpus/sql --output out.html   # manual end-to-end check
```

All of them must pass before a task is done. The CI runs them on Linux and
Windows, Python 3.11 to 3.13, plus a wheel build and smoke test.

## Layout

```
src/ivotrace/
  graph/      provenance graph model, ids, merge, serialization, JSON Schema
  parsers/    plugin API (base.py), registry, sql/ (built-in SQL parser)
  resolve/    schema catalog and name-resolution scopes
  analysis/   impact and coverage
  export/     OpenLineage and HTML exports (templates/)
  scanner.py  file discovery, decoding, cross-file resolution
  corpus.py   corpus runner and expected.json projection
  cli.py      command-line interface
  server/     FastAPI server (experimental): app, settings, instance lock, runner,
              api/ (routes, schemas), services/, db/ (models, migrations), security/
corpus/       code samples with expected lineage (the reference)
docs/         GRAPH_FORMAT.md, CLI.md, SERVER.md, WRITING_A_PARSER.md, openapi.json, adr/
scripts/      gen_schema.py, gen_openapi.py, update_corpus.py, coverage_score.py
tests/
planning/     private planning documents (Git-ignored, not for agents to publish)
```

Server work follows the `backend-api` skill; a later phase adds `frontend/`
(React), following the `frontend` skill.

## Code conventions

- Python 3.11+, `from __future__ import annotations`, full type hints, `mypy --strict` clean.
- Pydantic v2 for public data models, dataclasses for internal structures.
- Small modules with a docstring stating their responsibility.
- Public functions and models have docstrings; comments explain *why*, not *what*.
- Paths in outputs are relative to the scan root with `/` separators.
- Keep core dependencies minimal (`sqlglot`, `pydantic`, `jinja2`, `pyyaml`);
  anything else goes into an optional extra.

## Git conventions

- Conventional Commits: `feat(sql): resolve select star through CTEs`.
  Types: feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert.
- Small, coherent commits; one concern per commit.
- Branches: `<type>/<short-description>`, e.g. `feat/plsql-parser`.
- Update `CHANGELOG.md` (`[Unreleased]`) for user-visible changes.

## Definition of done

- [ ] Behavior covered by tests at the narrowest useful level; parser changes
      come with a corpus case whose `expected.json` was reviewed line by line.
- [ ] All commands above pass.
- [ ] Docs updated when usage, CLI or format changes; README states only what exists.
- [ ] No silent lineage guesses, no new nondeterminism, no network access.
- [ ] Summary to the user: what changed, how it was verified, known limits.

## Skills

Maintainers keep these skills in a local folder that is not part of the
repository. Without them, this file, `CONTRIBUTING.md` and the guides in
`docs/` are the reference.

| Skill | Use it when |
| --- | --- |
| `sql-lineage` | Changing the SQL parser, name resolution or edge semantics |
| `corpus-case` | Adding or updating a corpus case or `expected.json` |
| `parser-plugin` | Writing a new language parser (PL/SQL, SAS, COBOL…) |
| `graph-format` | Changing graph models, ids, serialization or the JSON Schema |
| `cli-and-exports` | Changing CLI commands, the HTML report or OpenLineage export |
| `backend-api` | Working on the FastAPI server, database, jobs or REST API |
| `auth-security` | Touching authentication, permissions, secrets, uploads or any trust boundary |
| `frontend` | Working on the React web interface |
| `connectors` | Adding Git, database catalog or OpenLineage connectors |
| `ai-assistant` | Working on the AI assistant, its tools or the MCP server |
| `release` | Preparing a release (user-invoked only) |
| `sprint` | Starting, running or closing a sprint from `planning/` (user-invoked only) |
