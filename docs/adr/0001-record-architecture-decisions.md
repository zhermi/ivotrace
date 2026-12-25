# 0001. Record architecture decisions

- Status: accepted
- Date: 2026-12-25

## Context

IvoTrace is built by a small team with coding agents, and will receive
contributions from people who were not there when decisions were made. Without a
written record, decisions get revisited by accident, or contradicted by a change
that looked harmless.

## Decision

Architecture decisions are recorded as short Markdown files in `docs/adr/`,
named `NNNN-short-title.md` and numbered in order. Each record has a status
(proposed, accepted, superseded by NNNN), a date, and three sections:
**Context**, **Decision** and **Consequences**. A record is not rewritten once
accepted: a new record supersedes it, and the old one links to its successor.

A decision deserves a record when it is hard to reverse, constrains
contributors, or affects users (formats, interfaces, dependencies, licensing,
security model).

## Consequences

- Contributors and agents can read why the project is the way it is before
  proposing to change it.
- Changing a recorded decision takes an explicit new record, reviewed like code.
- The index in [README.md](README.md) must be updated with every new record.
