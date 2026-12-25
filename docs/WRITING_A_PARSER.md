# Writing a parser plugin

A parser turns source files of one language (COBOL, SAS, a mapping sheet...)
into a fragment of the [provenance graph](GRAPH_FORMAT.md). IvoTrace finds
parsers through Python entry points, so a plugin is an ordinary package that
you can publish on PyPI or keep internal.

## The interface

```python
from pathlib import Path
from typing import Protocol

from ivotrace.parsers import ParseContext, ParseResult


class Parser(Protocol):
    name: str  # unique short name, e.g. "cobol"
    file_patterns: list[str]  # file name globs, e.g. ["*.cbl", "*.cob"]

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult: ...
```

`parse` receives the decoded text of one file (the scanner handles encodings
and line endings) and a `ParseContext`:

| Field | Description |
| --- | --- |
| `relative_path` | Path of the file relative to the scan root, with `/`. Use it in every `SourceLocation`. |
| `dialect` | Dialect requested with `--dialect`, or `None`. |
| `catalog` | Raw content of the `--schema` file (names not normalized), or `None`. |
| `definitions` | Schemas (`TableSchema`) of datasets defined by the other scanned files, keyed by dataset id. |
| `namespace` | Value of `--namespace`: use it as the system part of dataset ids when set. |
| `options` | Free-form options. |

It returns a `ParseResult`, a graph fragment with a few extra fields:

| Field | Description |
| --- | --- |
| `datasets`, `transformations`, `edges`, `coverage` | Graph elements, as described in [GRAPH_FORMAT.md](GRAPH_FORMAT.md). |
| `statements` | Number of units analyzed (statements, rows, steps...): the basis of the coverage percentage. Give `statement_index` in locations so that coverage can be counted per unit. |
| `definitions` | `TableSchema`s of the datasets this file defines **completely**. The scanner passes them to the other files and repeats the analysis until they stop changing, which is how lineage chains across files. |
| `dialect` | The dialect actually used, recorded in the metadata. |

## Rules

1. **Never raise for unsupported code.** Return a `CoverageEntry` with the
   file and line instead, and an `unknown` edge if a dependency may exist. A
   parser that raises is caught by the scanner and reported as
   `PARSER_CRASHED` for the whole file, which is much less useful.
2. **Never guess.** If two tables could provide a column, record `unknown`
   edges from both and a coverage entry; do not pick one.
3. **Be deterministic.** Same input, same output: no timestamps, no random
   ids, no dependence on dictionary order of external data. Use
   `ivotrace.graph.ids.transformation_id(file, text, occurrence)` and
   `column_id(dataset_id, name)` to build ids.
4. **No I/O.** Do not read other files, and never open network or database
   connections. Everything you need is in `text` and `context`.
5. **Locations everywhere.** Every transformation and coverage entry has a
   `SourceLocation` with 1-based, inclusive lines.

## A complete example

[`examples/mapping_parser.py`](examples/mapping_parser.py) reads CSV mapping
sheets (`source_table,source_column,target_table,target_column,rule`) and
turns each row into an edge: `direct` when the rule is empty, `transform`
otherwise. Incomplete rows become `MAPPING_ROW_INCOMPLETE` warnings with their
line number. It is about 120 lines and covers the whole interface; the test
suite runs it (`tests/test_plugin_example.py`).

The core of it:

```python
class MappingParser:
    def __init__(self) -> None:
        self.name = "mapping-csv"
        self.file_patterns = ["*.mapping.csv"]

    def parse(self, path: Path, text: str, context: ParseContext) -> ParseResult:
        result = ParseResult()
        rows = list(csv.DictReader(io.StringIO(text)))
        result.statements = len(rows)
        for index, row in enumerate(rows):
            line = index + 2  # the header is line 1
            location = SourceLocation(
                file=context.relative_path, start_line=line, end_line=line, statement_index=index
            )
            if not row["source_column"]:
                result.coverage.append(
                    CoverageEntry(
                        code="MAPPING_ROW_INCOMPLETE",
                        severity=Severity.WARNING,
                        message="row skipped: a table or column name is empty",
                        location=location,
                        parser=self.name,
                    )
                )
                continue
            ...  # add datasets, a transformation and an edge
        return result
```

## Packaging and registration

Declare the parser in the `pyproject.toml` of your package:

```toml
[project]
name = "ivotrace-mapping"
dependencies = ["ivotrace>=0.1"]

[project.entry-points."ivotrace.parsers"]
mapping-csv = "ivotrace_mapping:MappingParser"
```

The entry point may be a class (instantiated without arguments) or an
instance. After `pip install ivotrace-mapping`, `ivotrace scan` uses it for
every matching file. When several parsers match a file name, the first by name
wins. A plugin that fails to load is skipped with a warning and never breaks a
scan.

## Testing against the corpus

Add cases to the shared corpus under `corpus/<language>/<case>/`:

```
corpus/mapping/basic/
├── input/rules.mapping.csv   synthetic input, never real data
├── expected.json             expected lineage
├── case.json                 optional: {"dialect": ..., "schema": "schema.yaml"}
└── README.md                 what the case checks
```

`expected.json` is a readable projection of the graph (see
`ivotrace.corpus.project`): datasets with kind and columns, edges as
`source -> target [kind]` lines and coverage as `CODE file:line` lines.
Generate it with `uv run python scripts/update_corpus.py <case>`, then **read
it line by line**: the corpus is the reference, not a snapshot of whatever the
parser does today. `tests/test_corpus.py` runs every case, and
`scripts/coverage_score.py` prints the score per language and dialect.
