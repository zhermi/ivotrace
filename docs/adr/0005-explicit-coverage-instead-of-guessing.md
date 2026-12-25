# 0005. Explicit coverage instead of guessing lineage

- Status: accepted
- Date: 2026-12-25

## Context

Static analysis cannot understand everything: dynamic SQL, unresolved
`SELECT *`, unsupported constructs, ambiguous columns, syntax errors. A tool
that fills these gaps with plausible guesses produces a graph that looks
complete but cannot be trusted, which defeats the purpose of using lineage as
audit evidence.

## Decision

- **IvoTrace never guesses lineage.** When a dependency cannot be proven, the
  parser records an `unknown` edge (or no edge) and a **coverage entry** with a
  stable code (for example `SELECT_STAR_UNRESOLVED`), a severity, and the file
  and line to look at.
- Parsers **never raise** on code they do not understand: a malformed or
  hostile file produces coverage entries, not a crash.
- Coverage is a first-class output: `ivotrace coverage`, the coverage
  percentage of each scan, and impact results marked `unknown` when a path goes
  through an unproven edge.

## Consequences

- An incomplete but honest graph is preferred to a complete but wrong one.
  Coverage percentages are lower than what "best effort" tools claim, and the
  documentation must explain why.
- Users get an actionable list of what to fix or declare (for example a schema
  catalog to resolve `SELECT *`).
- Each unsupported construct deserves a corpus case proving that the gap is
  reported.
