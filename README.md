<div align="center">

# IvoTrace

**Every number has a story. IvoTrace proves it.**<br>
<sub>An open-source project by Ivoli</sub>

Open-source data provenance engine: column-level lineage from your code,
impact analysis, migration proofs and audit evidence.<br>
No agent in production. No cloud. Runs on your laptop, in CI or on your servers.

[Quickstart](#quickstart) ·
[Use cases](#use-cases) ·
[Supported languages](#supported-languages) ·
[Architecture](#architecture) ·
[Roadmap](#roadmap) ·
[Contributing](#contributing)

</div>

> **Status: pre-alpha.** IvoTrace is in its design and first-implementation phase.
> This README describes the target product; the [roadmap](#roadmap) shows what
> exists today and what is planned. Feedback and design partners are welcome.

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

> Target experience for the first release.

```sh
pip install ivotrace

# Analyze a folder of SQL files and open an interactive lineage report
ivotrace scan ./warehouse/sql --dialect oracle --output lineage.html

# What breaks downstream if this column changes?
ivotrace impact lineage.json --column sales.orders.amount

# Export to the OpenLineage standard (Marquez, DataHub, OpenMetadata…)
ivotrace export lineage.json --format openlineage --output events.json
```

## Use cases

| You need to… | IvoTrace gives you |
| --- | --- |
| **Understand legacy code** before anyone retires | A navigable column-level map of PL/SQL, SAS, SQL and COBOL, with generated documentation |
| **Review a change safely** | A pull request comment listing the tables, columns, reports and exports it affects |
| **Migrate** SAS, PL/SQL or SSIS to modern SQL | Lineage of the old and new pipelines, and a [data diff](#data-diff) proving they return the same results |
| **Answer an auditor** (BCBS 239, CSRD, GxP, VAT) | An evidence pack: the calculation chain of each figure, its controls, versions and approvals |
| **Let AI agents explain data** | An [MCP server](#ai-agents-mcp): "Where does `net_revenue` come from?" answered from the lineage graph |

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
break. Run it as a GitHub or GitLab Action to comment on every pull request.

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

### AI agents (MCP)

`ivotrace mcp` exposes the lineage graph to MCP clients as read-only tools:
search a column, trace its origin, list its impact, explain a transformation.
Agents read lineage metadata only, never your data.

### Open formats

- A documented, versioned JSON format for the provenance graph.
- Export to [OpenLineage](https://openlineage.io) so IvoTrace can feed the
  catalog you already use instead of replacing it.

## Supported languages

| Language | Status | Based on |
| --- | --- | --- |
| ANSI SQL, PostgreSQL, Oracle SQL, SQL Server (T-SQL), DuckDB, Snowflake, BigQuery | Planned: phase 1 | [sqlglot](https://github.com/tobymao/sqlglot) |
| Oracle PL/SQL (procedures, packages) | Planned: phase 2 | IvoTrace parser |
| SAS (DATA steps, PROC SQL, macros) | Planned: phase 2 | IvoTrace parser |
| SSIS packages, Informatica mappings | Planned: phase 3 | XML readers |
| COBOL, ABAP, Excel formulas | Wanted: contributions welcome | Plugins |

Each language is a **plugin**. See [Write a parser plugin](#write-a-parser-plugin).

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  Interfaces: CLI · CI Action · Web UI · MCP server            │
├──────────────────────────────────────────────────────────────┤
│  Evidence packs: BCBS 239 · CSRD · VAT · GxP · Migration      │
├──────────────────────────────────────────────────────────────┤
│  Engines: impact · data diff (DuckDB) · docs (LLM) · audit    │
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
from ivotrace.parsers import Parser, ParseResult

class CobolParser(Parser):
    name = "cobol"
    file_patterns = ["*.cbl", "*.cob"]

    def parse(self, path, text, context) -> ParseResult:
        ...  # return datasets, columns, edges and coverage entries
```

Every parser is tested against the shared **corpus**: real-world-style,
anonymized code samples with their expected lineage. Coverage scores are public,
so you can see how much each contribution improves.

## Roadmap

- [ ] **Phase 1: SQL engine.** CLI, column-level lineage for major SQL dialects,
      coverage report, HTML report, JSON and OpenLineage export.
- [ ] **Phase 2: Legacy.** PL/SQL and SAS parsers, impact analysis Action for
      GitHub and GitLab, MCP server.
- [ ] **Phase 3: Migration.** Web interface, DuckDB data diff, LLM-generated
      documentation, SSIS and Informatica readers.
- [ ] **Phase 4: Evidence.** Evidence pack format and the first industry pack.

## Community and Enterprise editions

IvoTrace's engine is and stays open source.

| Community (Apache 2.0) | Enterprise |
| --- | --- |
| All parsers, CLI, provenance format | Multi-user web interface, SSO, roles |
| OpenLineage, HTML and JSON exports | Industry evidence packs |
| CI Action, MCP server | Connectors for proprietary tools |
| Data diff | Large-scale diffs, signed reports, support |

## Contributing

Parser plugins, corpus samples, bug reports and documentation are all welcome.
Start with issues labeled `good first issue`.

- Write code, comments and documentation in English.
- Use [Conventional Commits](https://www.conventionalcommits.org/).
- Add a corpus sample with its expected lineage for every parser change.

## License

[Apache License 2.0](LICENSE). IvoTrace and Ivoli are trademarks of their owner; the license does not grant rights to use them.
