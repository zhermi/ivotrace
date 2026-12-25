<div align="center">

# IvoTrace

**Every number has a story. IvoTrace proves it.**<br>
<sub>An open-source project by Ivoli</sub>

Open-source data provenance engine: column-level lineage from your code,
impact analysis, migration proofs and audit evidence.<br>
No agent in production. No cloud. Runs on your laptop, in CI or on your servers.

[![CI](https://github.com/zhermi/ivotrace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhermi/ivotrace/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/zhermi/ivotrace/blob/main/LICENSE)

[Quickstart](#quickstart) ·
[Use cases](#use-cases) ·
[Supported languages](#supported-languages) ·
[Architecture](#architecture) ·
[Roadmap](#roadmap) ·
[Contributing](#contributing)

</div>

> **Status: pre-alpha.** The SQL engine (0.1) is implemented in this repository
> but not released yet. The rest of this README describes the target product;
> the [roadmap](#roadmap) shows what exists today and what is planned. Feedback
> and design partners are welcome.

## Why IvoTrace?

Banks, insurers, manufacturers and public bodies run on decades of SQL, PL/SQL,
SAS and COBOL. Nobody can say with certainty where a regulatory figure comes
from, what a change will break, or whether a migrated pipeline returns the same
numbers as the old one.

Regulators now ask for that certainty: BCBS 239 for risk data, CSRD for
sustainability reporting, GxP data integrity in life sciences, e-invoicing and
VAT traceability, the EU AI Act for training data. Existing lineage tools are
either closed and expensive, or limited to modern SQL.

IvoTrace reads the code you already have and turns it into **proof**:

- **Column-level lineage** reconstructed statically from source code and query
  logs, without connecting to production systems.
- **Explicit coverage.** When a construct cannot be analyzed, IvoTrace says so
  and shows where. It never guesses silently.
- **Evidence you can hand to an auditor**: reproducible, hashed and versioned.

## Quickstart

IvoTrace is not on PyPI yet: install it from a clone of this repository.

```sh
pip install .

# Analyze a folder of SQL files: provenance graph and offline HTML report
ivotrace scan ./warehouse/sql --dialect oracle --output lineage.json --output lineage.html

# What could not be analyzed, with file and line
ivotrace coverage lineage.json

# What breaks downstream if this column changes?
ivotrace impact lineage.json --column sales.orders.amount

# Export to the OpenLineage standard (Marquez, DataHub, OpenMetadata…)
ivotrace export lineage.json --format openlineage --output events.json
```

See the [CLI reference](https://github.com/zhermi/ivotrace/blob/main/docs/CLI.md) for every command and option.

## Use cases

| You need to… | IvoTrace gives you |
| --- | --- |
| **Understand legacy code** before anyone retires | A navigable column-level map of PL/SQL, SAS, SQL and COBOL, with generated documentation |
| **Review a change safely** | A pull request comment listing the tables, columns, reports and exports it affects |
| **Migrate** SAS, PL/SQL or SSIS to modern SQL | Lineage of the old and new pipelines, and a [data diff](#data-diff) proving they return the same results |
| **Answer an auditor** (BCBS 239, CSRD, GxP, VAT) | An evidence pack: the calculation chain of each figure, its controls, versions and approvals |
| **Explain data in plain language** | A built-in [AI assistant](#ai-assistant): "Where does `net_revenue` come from?" answered from the lineage graph, with clickable sources |
| **Let external AI agents use lineage** | An [MCP server](#ai-agents-mcp) for Claude, ChatGPT and other MCP clients |

## Features

### Column-level lineage

IvoTrace parses each statement, resolves tables, aliases, CTEs, subqueries and
`SELECT *`, and records how every output column is derived:

| Edge kind | Meaning |
| --- | --- |
| `direct` | The value is copied as is |
| `transform` | The value is computed from inputs (expression, function, cast) |
| `aggregate` | The value summarizes several input rows |
| `filter` | The input decides which rows exist, not their values (`WHERE`, `HAVING`) |
| `join` | The input decides how rows are matched |
| `unknown` | The construct is not supported yet: reported in the coverage report |

Every node and edge points back to the **file, line and statement** it comes from.

### Impact analysis

Walk the graph downstream from any table or column to see what a change would
break. A GitHub or GitLab Action that comments on every pull request is planned.

### Data diff

Compare two datasets, before and after a migration, with DuckDB: row counts,
keys present on only one side, and the columns and values that differ. Results
are summarized and linked to the lineage of both pipelines.

### Evidence packs

A ZIP archive an auditor can verify on their own:

```
evidence-pack/
├── manifest.json        Scope, tool version, source commit, timestamps
├── lineage.json         Provenance graph of the figures in scope
├── coverage.json        What could and could not be analyzed
├── checks/              Data diff and control results
├── report.html          Human-readable report
└── SHA256SUMS           Hashes of every file
```

Industry packs (BCBS 239, CSRD, VAT and e-invoicing, GxP, migration sign-off)
add the structure and wording each regulator expects.

### AI assistant

An optional assistant, **off until an administrator connects a provider**:

- **Explain** a column's origin, an impact analysis or a 300-line PL/SQL
  procedure in plain language.
- **Document** tables and columns: suggestions you review and approve, always
  labeled as AI-generated.
- **Summarize** the impact of a pull request for non-technical reviewers.

How it stays trustworthy:

- **Grounded in the graph.** The assistant never infers lineage. It calls the
  same read-only tools as the MCP server and answers only from their results,
  citing the datasets and columns it used.
- **Your choice of model**, including a **local model** (Ollama, LM Studio,
  vLLM) so that nothing leaves your network. Any OpenAI-compatible endpoint
  works; Anthropic and Mistral are supported directly.
- **You control what is sent**: metadata only (table and column names), or
  metadata and SQL excerpts.
- **Same permissions as the user**, and every request is recorded in the audit log.
- AI-generated text is never used to compute lineage.

### AI agents (MCP)

`ivotrace mcp` exposes the lineage graph to MCP clients as read-only tools:
search a column, trace its origin, list its impact, explain a transformation.
Agents read lineage metadata only, never your data. The built-in assistant uses
the same tools.

### Open formats

- A [documented, versioned JSON format](https://github.com/zhermi/ivotrace/blob/main/docs/GRAPH_FORMAT.md) for the provenance
  graph, with a [JSON Schema](https://github.com/zhermi/ivotrace/blob/main/docs/graph-format.schema.json).
- Export to [OpenLineage](https://openlineage.io) so IvoTrace can feed the
  catalog you already use instead of replacing it.

## Supported languages

| Language | Status | Based on |
| --- | --- | --- |
| ANSI SQL, PostgreSQL, Oracle SQL, SQL Server (T-SQL), DuckDB, Snowflake, BigQuery | Available: 0.1 (unreleased) | [sqlglot](https://github.com/tobymao/sqlglot) |
| Oracle PL/SQL: static SQL of anonymous blocks | Available: 0.1 (unreleased) | [sqlglot](https://github.com/tobymao/sqlglot) |
| Oracle PL/SQL (procedures, packages, variables) | Planned: 0.9 | IvoTrace parser |
| SAS (DATA steps, PROC SQL, macros) | Planned: after 1.0 | IvoTrace parser |
| SSIS packages, Informatica mappings | Planned: after 1.0 | XML readers |
| COBOL, ABAP, Excel formulas | Wanted: contributions welcome | Plugins |

Each language is a **plugin**. See [Write a parser plugin](#write-a-parser-plugin).

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  Interfaces: CLI · CI Action · Web UI · AI assistant · MCP    │
├──────────────────────────────────────────────────────────────┤
│  Evidence packs: BCBS 239 · CSRD · VAT · GxP · Migration      │
├──────────────────────────────────────────────────────────────┤
│  Engines: impact · data diff (DuckDB) · AI tools · audit      │
├──────────────────────────────────────────────────────────────┤
│  Provenance graph: open JSON format + OpenLineage export      │
├──────────────────────────────────────────────────────────────┤
│  Parser plugins: SQL (sqlglot) · PL/SQL · SAS · COBOL · …     │
└──────────────────────────────────────────────────────────────┘
```

- **Python 3.11+** core, distributed as a single package with an `ivotrace` command.
- **sqlglot** for SQL parsing, **DuckDB** for data diffs and local queries.
- **FastAPI + React** web interface, bundled inside the Python package.
- No telemetry. No network access unless you enable an LLM provider.

## Write a parser plugin

A parser turns source files into provenance graph fragments. Plugins are
discovered through Python entry points:

```toml
# pyproject.toml of your plugin
[project.entry-points."ivotrace.parsers"]
cobol = "ivotrace_cobol:CobolParser"
```

```python
from pathlib import Path

from ivotrace.parsers import ParseContext, ParseResult


class CobolParser:
    def __init__(self) -> None:
        self.name = "cobol"
        self.file_patterns = ["*.cbl", "*.cob"]

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        # Return datasets, transformations, edges and coverage entries.
        return ParseResult()
```

See [Writing a parser](https://github.com/zhermi/ivotrace/blob/main/docs/WRITING_A_PARSER.md) and the complete
[example plugin](https://github.com/zhermi/ivotrace/blob/main/docs/examples/mapping_parser.py).

Every parser is tested against the shared **corpus**: synthetic code samples
with their expected lineage, in [`corpus/`](https://github.com/zhermi/ivotrace/tree/main/corpus). Coverage scores are public,
so you can see how much each contribution improves.

## Roadmap

- [x] **0.1: SQL engine.** CLI, column-level lineage for major SQL dialects,
      coverage report, HTML report, JSON and OpenLineage export.
- [ ] **0.5: Server.** Web interface, accounts and roles, API tokens, Git
      sources, scan history and comparison.
- [ ] **0.9: Enterprise ready.** Database schema catalogs (PostgreSQL, SQL
      Server, Oracle), OIDC single sign-on, OpenLineage push, CI Action, MCP
      server, AI assistant ("Explain"), PL/SQL parser, Docker image, SBOM and
      signed releases.
- [ ] **1.0: First production release.** Stable formats and API, upgrade and
      backup tooling, complete documentation.
- [ ] **After 1.0:** assistant chat and AI documentation, SAS parser, SSIS and
      Informatica readers, DuckDB data diff, evidence packs.

## Community and Enterprise editions

IvoTrace's engine is and stays open source.

| Community (MIT) | Enterprise |
| --- | --- |
| All parsers, CLI, provenance format | Multi-user web interface, SSO, roles |
| OpenLineage, HTML and JSON exports | Industry evidence packs |
| CI Action, MCP server | Connectors for proprietary tools |
| Data diff | Large-scale diffs, signed reports, support |

## Contributing

Parser plugins, corpus samples, bug reports and documentation are all welcome.
Start with issues labeled `good first issue` and read [CONTRIBUTING.md](https://github.com/zhermi/ivotrace/blob/main/CONTRIBUTING.md).

- Write code, comments and documentation in English.
- Use [Conventional Commits](https://www.conventionalcommits.org/).
- Add a corpus sample with its expected lineage for every parser change.

## License

[MIT License](https://github.com/zhermi/ivotrace/blob/main/LICENSE). IvoTrace and Ivoli are trademarks of their owner; the license does not grant rights to use them.
