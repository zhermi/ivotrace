# 0006. On-premises instances without telemetry

- Status: accepted
- Date: 2026-12-25

## Context

IvoTrace reads the code of data pipelines: table and column names, business
rules and SQL. For banks, insurers, healthcare and public bodies, this is
sensitive information, and sending it to a third party triggers long security
reviews or is simply forbidden.

## Decision

- IvoTrace runs **where the code is**: on a laptop, in CI, or as a
  **single-tenant instance** installed by the customer (pip or Docker). There
  is no IvoTrace-operated SaaS.
- The engine makes **no network call and sends no telemetry**. It reads only
  the files it is given, and never connects to production databases or
  executes the analyzed code.
- Optional features that call out (LLM providers, connectors, OpenLineage
  push) are **off by default** and enabled explicitly by an administrator.
- The HTML report is a single static file with no external resources, so it
  works offline.

## Consequences

- Security questionnaires are short: nothing leaves the customer's network
  unless they configure it.
- The project gets no usage statistics; feedback must come from users through
  issues and discussions.
- Every feature that needs the network must be designed as an opt-in, with a
  clear statement of what is sent.
