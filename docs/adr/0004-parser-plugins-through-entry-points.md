# 0004. Parser plugins through entry points

- Status: accepted
- Date: 2026-12-25

## Context

The languages that carry lineage in real companies are many and specialized:
PL/SQL, SAS, SSIS, Informatica, COBOL, ABAP, Excel. No single team can write
them all, and some parsers may be proprietary. Contributors need a way to add a
language without changing IvoTrace itself.

## Decision

- A parser implements the `Parser` protocol of `ivotrace.parsers`: a `name`,
  `file_patterns`, and `parse(path, text, context) -> ParseResult`, returning a
  graph fragment (datasets, transformations, edges, coverage).
- Plugins are discovered through the **`ivotrace.parsers` entry point group**
  of installed packages. Built-in parsers (SQL) are registered first.
- Plugins are loaded in sorted order. A plugin that fails to load, or does not
  implement the protocol, is skipped with a warning and never breaks a scan.
- Connectors will use a separate `ivotrace.connectors` group, following the
  same rules.

## Consequences

- A language is a separate Python package that users install next to IvoTrace;
  no registration code or configuration file is needed.
- The parser API is a public contract: changes must stay compatible or be
  announced, and the guide [WRITING_A_PARSER.md](../WRITING_A_PARSER.md) and
  its example plugin must follow.
- Every parser is measured against the shared corpus, so contributions can be
  compared objectively.
