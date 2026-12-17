# Changelog

Versions are YEAR.MONTH.PATCH: see [Releasing](docs/05_infrastructure/runbooks/01_releasing.md).

## Unreleased

- Two more test runners: dotnet test, and swift test (XCTest and Swift
  Testing). A CAUGHT names the test that caught the break, and code that
  does not compile is reported as a compile error, not a failing test.
- `seeitfail check` finds a cargo test spec whose expected test is gone,
  from the `#[test]` functions in the crate's `src/` and `tests/`, and a
  Jest or Vitest spec whose expected test is gone, from the test files the
  command names, without running them.

## 2026.12.3 (2026-12-15)

- `seeitfail run` no longer runs a command a last time after the restore
  when nothing it builds could hold the broken code: `pytest`,
  `python -m pytest`, `go test`, `node --test`, and `jest` or `vitest`, by
  name or through `npx`. The file reading back byte for byte proves the
  restore. A shell command, a runner started through a launcher such as
  `uv run` or `npm run`, and every other runner still run again.
- Writing specs: how to let Go's test cache answer the clean run. Name the
  package and leave out `-count=1`, as the Go example now does.
- `seeitfail check` is about twice as fast on a large set of specs: each
  spec's path is worked out once rather than once per mutation, and each
  version of a pytest or Go test file is read once.
- A file that something else saves while its mutation runs (an editor, a
  formatter, another program) is no longer written over when seeitfail puts
  the original back: it is left as it is, the original stays in the temp
  folder, and the run stops with an error that says where.

## 2026.12.2 (2026-12-15)

- Five more test runners: Jest, Vitest, cargo test, RSpec and Maven.  A
  CAUGHT names the test that caught the break, and a file that fails to load
  or compile is reported as a compile error, not a failing test.  Maven's
  Surefire reports are read without a `junit` pattern, as Gradle's are
  (#6 to #10).

## 2026.12.1 (2026-12-15)

- Verdicts in colour in a terminal: CAUGHT green, MISSED and UNRESTORED red,
  WRONG REASON, SKIP and STALE yellow, and the closing count green when
  everything was caught and red when anything was not.  `NO_COLOR` keeps
  the output plain; `FORCE_COLOR` colours it when it is not a terminal.
- The README opens with a recording of a real run.

## 2026.12.0 (2026-12-15)

The first release.

- `seeitfail run` breaks the code as each spec says, one mutation at a time,
  runs the command that should notice, and puts the code back.
- `seeitfail check` finds mutations that no longer match the code, without
  running anything.
- `seeitfail list` lists mutations, and `seeitfail find` lists the mutations
  that depend on a file or run a test file.
- Specs in plain text, with code written exactly as it is, or in JSON.
- Colour codes in a command's output are removed before the expected text
  is looked for, so a coloured report matches the same spec.
- Knows how pytest, flutter test, dart test, go test, node --test and Gradle
  report a failing test, and reads any JUnit XML report.
- A GitHub Action and a pre-commit hook.
