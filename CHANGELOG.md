# Changelog

Versions are YEAR.MONTH.PATCH: see [Releasing](docs/05_infrastructure/runbooks/01_releasing.md).

## Unreleased

## 2027.1.0 (2027-01-02)

- `seeitfail convert SPEC` prints a JSON spec in plain text, or a plain-text
  spec in JSON; `--out` writes it to a new file. What it writes is read back
  first, and must say exactly what the first spec does.
- A mutation can be for Windows, Linux or macOS only, with the field `os`. On
  any other system `seeitfail run` leaves it out, and passes without it.
- `bun test` names the tests that failed, and a test file that stops before
  its tests run is reported as a compile error.
- `cargo test --quiet` names the tests that failed, and `check` finds an
  expected one that is gone.
- An error in unittest's `setUpClass`, `setUpModule` and the like no longer
  counts as a failing test. Neither does its summary, `FAILED (errors=1)`,
  behind another command such as `make test`.
- `check` compares the whole name of a pytest class: it used to find
  `TestCart` when only `TestCartNew` was left.
- `check` no longer takes what a `go test` flag is given, such as the pattern
  in `-run '.*Refund'`, for a package that does not exist.
- `check` reports an `expect` that holds a duration of `dotnet test` in
  seconds or minutes, or one of Swift Testing with its number of issues. A
  parameter in a pytest test's name, such as `test_ttl[30 ms]`, no longer
  counts as one.
- On Windows, the spec that `from-commit` prints can be sent to a file: it is
  UTF-8, as `--out` writes it. A spec in another encoding is refused by name,
  where it used to end in a Python error.
- `check` no longer calls a Flutter mutation stale because its `expect` names
  the variant a test ran for, as in `it closes (variant:
  TargetPlatform.windows) [E]`. flutter test adds that to the name itself, so
  no test file holds it. `from-commit` now also reads a variant that holds
  brackets, such as `(variant: Size(800.0, 600.0))`.
- A Dart test's name may write a character by its code, such as `\u2019`: it
  is read as that character, and `check` no longer calls the test gone.

## 2026.12.7 (2026-12-29)

- A skill for coding agents, in `plugin/skills/seeitfail`: it teaches an
  agent to prove each test it writes can fail, by writing a spec, running it
  and reporting the verdict. The repository is also a Claude Code plugin, and
  `npx skills add Marshal-GG/seeitfail` installs the skill for other agents.
- `seeitfail from-commit SHA` writes the spec that keeps a bug fix guarded:
  it undoes each code hunk of the commit, runs the tests the commit added or
  changed, and prints a mutation for each hunk a test noticed, for you to
  review. Hunks no test noticed are listed, not written. It reads tests for
  pytest, go test, cargo test, dart test, flutter test, Jest, Vitest and
  node --test.
- `check` also reports an `expect` that holds a duration in milliseconds,
  such as `(1.234ms)` on a node --test line.
- `seeitfail restore` puts back the files a run killed outright (`kill -9`,
  a crash, a power cut) left changed, from the copies it keeps in the temp
  folder. A file that has changed since the run wrote it is refused, not
  overwritten. `seeitfail run` warns at its start when such copies are
  waiting.
- When a mutation's old text has moved, `check` offers the mutation as it
  would fit the code now: the closest match in the file, with the new text
  changed the same way. Nothing is offered when the match is not close, when
  two places match about as well, or when the code changed where the mutation
  edits it. `check --fix` writes the offers into their specs, changing nothing
  else; each is unproved until it runs.
- `seeitfail suggest` finds weak tests in the code you change: it breaks the
  lines you changed, one small edit at a time, runs your tests against each,
  and lists the edits no test noticed, for you to judge. It reads what you have
  not committed yet, a commit, or everything since a branch, in 14 languages.
  The edits a test caught can be kept as a spec.
- A test file that stops before its tests run, on a syntax error for instance,
  is reported as a compile error, not a failing test, for node --test, flutter
  test and dart test too.
- Ctrl+C pressed several times in a row no longer leaves a file broken. The
  first stops the run; the others wait until the file is back.
- A `conftest.py` that does not load is reported as a compile error for pytest.
- `check` knows more of Rust's tests: those of `#[tokio::test]`, `#[rstest]`
  and the like, those in `quickcheck!`, and one that runs for several cases.
  It no longer judges names in a crate whose own macro writes the tests.
- `seeitfail run` reports a file it cannot write as SKIP and goes on.
- A CAUGHT names the pytest subtest that failed, from its `SUBFAILED` line. It
  used to name nothing.
- When a command fails without the mutation, the reason names the tests that
  failed or the first error, not the last line of the output. On Linux and
  macOS it also says when the command was killed.

## 2026.12.6 (2026-12-21)

- `seeitfail check` finds a dotnet test spec whose expected test is gone, from
  the `.cs` files of the project the command tests.
- `seeitfail check` finds a swift test spec whose expected XCTest case is
  gone, from the Swift files in the package's `Tests` folder.
- `seeitfail check` finds a PHPUnit spec whose expected test is gone, from
  the test files the command names.

## 2026.12.5 (2026-12-20)

- `seeitfail check` finds a python -m unittest spec whose expected test is
  gone, from the test modules the command names.
- `seeitfail check` warns when an `expect` includes a test duration from Go,
  dotnet, XCTest or Swift Testing, which would match only equally fast runs.

## 2026.12.4 (2026-12-19)

- Four more test runners: dotnet test, swift test (XCTest and Swift
  Testing), python -m unittest and PHPUnit. A CAUGHT names the test that
  caught the break, a PHPUnit test that takes its data from a provider
  included, and code that does not compile, or a test module that does
  not load, is reported as a compile error, not a failing test.
- `seeitfail check` finds a spec whose expected test is gone, without
  running anything, for more runners: cargo test, from the `#[test]`
  functions in the crate's `src/` and `tests/`; Jest, Vitest and node
  --test, from the test files the command names; Gradle and Maven, from the
  `@Test` methods of the Java and Kotlin tests; and RSpec, whose expected
  example may also have moved to another line. An RSpec file may hold
  one-line `let`, `let!` and `subject` helpers and simple `before`,
  `after` and `around` blocks; a file `check` cannot follow is skipped.
- `seeitfail check` reads a pytest expect whose file name holds a space,
  or that names an absolute Windows path. It used to skip one, and call
  the mutation up to date after its test was gone.
- `FORCE_COLOR=0` asks for plain output; any other value still forces
  colour.
- A test whose own failure message says "command not found" is judged on
  its failure, no longer taken for a command that never started.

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
