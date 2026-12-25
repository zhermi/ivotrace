# 0003. Versioned graph format with deterministic ids

- Status: accepted
- Date: 2026-12-25

## Context

Lineage is only useful as proof if it can be reproduced, reviewed and compared
over time. Users commit `lineage.json` to Git, diff two scans, and feed the
graph to other tools. Random ids, timestamps or dictionary order would make two
scans of the same code differ, and an undocumented format would lock users in.

## Decision

- The provenance graph has a **public, versioned JSON format**
  (`format_version`, currently 1), documented in
  [GRAPH_FORMAT.md](../GRAPH_FORMAT.md), with a JSON Schema generated from the
  Pydantic models and checked in CI.
- **Ids are derived from content**, never random: datasets from their
  normalized qualified name (`oracle://SALES.ORDERS`), columns from their
  dataset (`<dataset id>#<column>`), transformations from a SHA-256 of the file
  path and the whitespace-collapsed statement text.
- **Serialization is canonical**: sorted elements and keys, fixed formatting,
  and no timestamp unless the user asks for one (`--timestamp` or
  `SOURCE_DATE_EPOCH`).
- The format stays **backward compatible**; an incompatible change requires a
  new `format_version`, and readers reject versions they do not know.

## Consequences

- The same input gives byte-identical output on every OS and Python version;
  a test checks it under several `PYTHONHASHSEED` values.
- Moving a statement within a file keeps its transformation id; editing its
  text gives a new one, which is the desired behavior for audit.
- Graphs from several files and parsers merge without id conflicts.
- Every change to the models is a change to a public contract and must update
  the documentation and the schema in the same change.
