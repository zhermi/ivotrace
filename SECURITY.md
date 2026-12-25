# Security policy

## Supported versions

IvoTrace is in pre-alpha. Security fixes are made on the latest release only.

## Reporting a vulnerability

Please **do not open a public issue**. Report vulnerabilities privately through
GitHub's "Report a vulnerability" button in the Security tab of the repository.

Include the IvoTrace version, a description of the issue and, if possible, a
minimal reproduction. You will get an acknowledgement within 5 working days and
a plan for a fix after triage. Please give us reasonable time to release a fix
before any public disclosure; we credit reporters who wish to be named.

## Security model

IvoTrace analyzes source code **statically**:

- it never connects to databases and never executes the analyzed code;
- it makes no network call and sends no telemetry;
- it only reads the files and folders given on the command line, plus the
  schema catalog file, and it runs `git rev-parse` / `git status` in the
  scanned folder to record the source commit;
- the HTML report is a static file with no external resources.

Treat analyzed code as untrusted input: a malformed or hostile file must never
cause anything worse than a coverage entry. Reports of crashes, hangs or
excessive memory use on crafted input are welcome as security issues.

Lineage files (`lineage.json`, HTML reports) contain table and column names
and SQL excerpts from your code: share them with the same care as the code.
