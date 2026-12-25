## What changes

<!-- What changes for users, and why. Link the issue if there is one. -->

## How it was verified

<!-- Tests added, commands run, corpus cases reviewed. -->

## Known limits

<!-- What is not handled yet, and is reported in the coverage. -->

## Checklist

- [ ] Behavior covered by tests at the narrowest useful level; parser changes come with a corpus
      case whose `expected.json` was reviewed line by line.
- [ ] `ruff format`, `ruff check`, `mypy`, `pytest`, `scripts/gen_schema.py --check` and
      `scripts/coverage_score.py` pass.
- [ ] Docs updated when usage, CLI or format changes; the README states only what exists.
- [ ] No silent lineage guesses, no new nondeterminism, no network access.
- [ ] Graph format kept backward compatible, or `FORMAT_VERSION` bumped and the schema regenerated.
- [ ] `CHANGELOG.md` updated under *Unreleased* for user-visible changes.
- [ ] Code, comments and docs in English; synthetic data only; no secrets.
