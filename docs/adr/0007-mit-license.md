# 0007. MIT license

- Status: accepted
- Date: 2026-12-25

## Context

IvoTrace was first prepared under the Apache License 2.0. Before the first
public release, the license was reconsidered: the goal is the widest adoption
of the engine and its format, including inside companies whose legal teams
review every license, and the simplest possible terms for contributors.

## Decision

- IvoTrace is licensed under the **MIT License** (`LICENSE`). The `NOTICE` file
  required by the Apache license is removed.
- Third-party files keep their own license: the OpenLineage JSON Schemas
  vendored for tests stay under Apache 2.0, with their license text in
  `tests/fixtures/openlineage/LICENSE`. They are not part of the wheel.
- The license does not grant any right to use the IvoTrace and Ivoli names and
  logos.
- Dependencies must be compatible with MIT (permissive licenses such as MIT,
  BSD or Apache 2.0).

## Consequences

- Short, well-known terms that legal teams approve quickly.
- Unlike Apache 2.0, MIT has no explicit patent grant; this is accepted for an
  engine that implements well-known analysis techniques.
- Commercial editions can be built on the open-source engine, which stays open.
