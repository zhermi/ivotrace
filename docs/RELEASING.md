# Releasing IvoTrace

Releases are built and published by `.github/workflows/release.yml` when a tag
`v<version>` is pushed. Nobody uploads files by hand, and no PyPI token is
stored: the workflow uses [Trusted Publishing](https://docs.pypi.org/trusted-publishers/).

## What the workflow does

1. Runs the whole CI (`ci.yml`): lint, types, tests on Linux and Windows with
   Python 3.11 to 3.13, wheel build and smoke test.
2. Checks that the tag matches `__version__` in `src/ivotrace/__init__.py`, and
   refuses development, post and local versions.
3. Builds the wheel and the sdist (`uv build`), checks them with
   `twine check --strict` and computes `SHA256SUMS`.
4. Installs the wheel in a clean environment on Linux and Windows, checks
   `ivotrace --version`, scans the corpus twice (byte-identical output) and
   exports OpenLineage events.
5. Publishes:
   - a **pre-release** (`0.2.0rc1`, `0.2.0b1`, `0.2.0a1`) to **TestPyPI** only;
   - a **final release** (`0.2.0`) to **PyPI**, then creates the GitHub release
     with the changelog section, the distributions and `SHA256SUMS`.

## One-time setup

- GitHub environments `testpypi` and `pypi` in the repository settings. The
  `pypi` environment requires a maintainer's approval before publishing.
- A trusted publisher on [TestPyPI](https://test.pypi.org/manage/account/publishing/)
  and on [PyPI](https://pypi.org/manage/account/publishing/): project `ivotrace`,
  owner and repository of this GitHub repository, workflow `release.yml`,
  environment `testpypi` or `pypi`.

## Steps

1. Make sure `CHANGELOG.md` describes every user-visible change under
   `[Unreleased]`, and that the CI of `main` is green.
2. In a pull request `chore(release): <version>`: set `__version__`, move the
   `[Unreleased]` entries under `## [<version>] - <YYYY-MM-DD>` (final releases
   only), regenerate `docs/openapi.json` (it records the version:
   `uv run python scripts/gen_openapi.py`) and update the README status if a
   milestone is reached.
3. After the merge, tag the merge commit and push the tag:
   `git tag -a v<version> -m "IvoTrace <version>" && git push origin v<version>`.
4. Follow the workflow run; approve the `pypi` deployment when asked.
5. Check the result in a fresh environment:
   `pip install ivotrace==<version> && ivotrace --version` (for a pre-release:
   `pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ ivotrace==<version>`).
