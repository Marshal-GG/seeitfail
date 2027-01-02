<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Marshal-GG/seeitfail/main/docs/assets/banner-dark.png">
    <img alt="seeitfail" src="https://raw.githubusercontent.com/Marshal-GG/seeitfail/main/docs/assets/banner-light.png" width="520">
  </picture>
</h1>

<p align="center">Mutation testing you control. Any language, any test runner, zero dependencies.</p>

<h3 align="center">100% coverage. Every test green.<br>And one bug none of them would catch.</h3>

<p align="center">
  <img alt="Three tests pass and coverage reads 100%. Then seeitfail breaks the code three ways: two breaks are caught, and the third, the rounding, is missed." src="https://raw.githubusercontent.com/Marshal-GG/seeitfail/main/docs/assets/demo.gif">
</p>

<p align="center">
  A test that can't fail is decoration. seeitfail breaks your code on purpose<br>
  and proves the test that guards it fails, or shows you that nothing does.
</p>

<p align="center">
  <a href="https://pypi.org/project/seeitfail/"><img alt="PyPI" src="https://img.shields.io/pypi/v/seeitfail"></a>
  <a href="https://pypi.org/project/seeitfail/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/seeitfail"></a>
  <a href="https://github.com/Marshal-GG/seeitfail/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Marshal-GG/seeitfail/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/Marshal-GG/seeitfail/blob/main/LICENSE"><img alt="Licence" src="https://img.shields.io/pypi/l/seeitfail"></a>
</p>

```sh
pipx install seeitfail
```

Python 3.11 or newer, nothing else to install, and your tests can be in any language.
`uv tool install seeitfail` and `pip install seeitfail` work too.

## Why you'll want it

- **Coverage can't tell you this.** A line that runs is not a line that is checked.
- **The right test, for the right reason.** You name the test that must fail and the failure it
  must show. Any other failure reads WRONG REASON, never a pass.
- **Your code comes back exactly.** Byte for byte, even if you stop a run halfway.
- **Any language, any test runner.** pytest, `python -m unittest`, Jest, Vitest, `node --test`,
  `bun test`, `go test`, `cargo test`, RSpec, `flutter test`, `dart test`, Gradle, Maven,
  `dotnet test`, `swift test` and PHPUnit name the test that caught the break. Other commands are
  judged by their exit code.
- **Seconds, not hours.** Only the tests you name run: the clip above judges three breaks in about
  three seconds.
- **Made for tests written by AI.** An agent can write a test that passes without testing anything.
  Make it prove the test fails when the fix is undone.

## Try it in a minute

Say `billing/refunds.py` refuses a refund that nobody approved, and a test checks that it does:

```python
if not approved:
    raise RefundError("needs approval")
```

Write a spec, `seeitfail/refunds.txt`, at the top of your project:

```text
=== a refund needs approval
file: billing/refunds.py
cmd: pytest tests/test_refunds.py
expect: FAILED tests/test_refunds.py::test_refund_needs_approval
--- old
if not approved:
--- new
if False:
--- end
```

Then run it:

```console
$ seeitfail run
CAUGHT a refund needs approval: FAILED tests/test_refunds.py::test_refund_needs_approval - Failed: DID NOT RA...

1 of 1 caught
```

The old text must appear exactly once in the file. Code between the markers is taken exactly as
written, over as many lines as you need. `expect` names the failure that proves the right test
caught the change. Without it, any failure counts, even a syntax error. Specs can also be written
in JSON.

## How it compares

| | Line coverage | Mutation testing tools | seeitfail |
|---|:---:|:---:|:---:|
| Notices a test that cannot fail | ✗ | ✓ | ✓ |
| You choose exactly what breaks | | ✗ | ✓ |
| Names the test that must fail, and why | | ✗ | ✓ |
| One tool for every language | ✗ | ✗ | ✓ |
| Finds weak tests you did not know about | ✗ | ✓ | In the code you change |

Mutation testing tools generate hundreds of changes and give your suite a score. seeitfail does a
narrower job: it proves the guards you care about are tested, and keeps that proof. The two work
well together: [how to use both](https://github.com/Marshal-GG/seeitfail/blob/main/docs/00_overview/02_compared_with_mutation_testing.md).

## Verdicts

| Verdict | What it means |
|---|---|
| CAUGHT | The command failed the way `expect` says. The test does its job. |
| MISSED | The command passed with the code broken. The test does not check this. |
| WRONG REASON | The command failed, but not with the expected failure. Often the change stopped the code compiling. |
| SKIP | Nothing was proved: the old text was not found, the command did not start, it failed even without the change, or it hung. |
| UNRESTORED | The command fails after the code was put back, so something it built still holds the change. |

Each command first runs once on the untouched code, so a test that was already failing can never
count as a catch.
In a terminal, each verdict comes in its colour: CAUGHT green, MISSED red. `NO_COLOR` keeps the
output plain, and `FORCE_COLOR` colours it anywhere.

## Commands

```sh
seeitfail run [SPEC...]     # break the code, run the tests, put the code back
seeitfail check [SPEC...]   # check that every spec still matches the code; runs nothing
seeitfail list [SPEC...]    # list the mutations
seeitfail find FILE         # list the mutations that depend on a file
seeitfail suggest --cmd CMD # break the lines you changed, and list what no test notices
seeitfail from-commit SHA   # write the spec that keeps a bug fix guarded, from its commit
seeitfail restore           # put back the files a run that was killed left changed
seeitfail convert SPEC      # print a spec in the other format, JSON or plain text
```

Without a SPEC, seeitfail reads every spec (`.txt` or `.json`) in the `seeitfail` folder at the
top of your git repository. `seeitfail check` takes seconds, so it fits in CI: it fails when a
change to the code has left a spec behind.

## In CI

```yaml
- uses: Marshal-GG/seeitfail@v2026.12.7
  with:
    command: check
```

`check` on every push takes seconds; `run` breaks the code and runs your tests. There is a
pre-commit hook too: [continuous integration](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/04_continuous_integration.md).

## With a coding agent

A skill teaches your coding agent to prove the tests it writes can fail: it writes the spec, runs
it and reports the verdict, and a MISSED is reported as a finding, never as a pass. In Claude Code:

```sh
claude plugin marketplace add Marshal-GG/seeitfail
claude plugin install seeitfail@seeitfail
```

Other agents that read skills: `npx skills add Marshal-GG/seeitfail`. More in
[with a coding agent](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/06_coding_agents.md).

## Test runners

seeitfail can run any command. For these, it also knows how a failing test is reported, so a
CAUGHT names the test that caught the break:

- pytest
- python -m unittest
- Jest and Vitest
- node --test
- bun test
- go test
- cargo test
- RSpec
- flutter test and dart test
- Gradle and Maven, and anything else that writes JUnit XML reports
- dotnet test
- swift test
- PHPUnit

For pytest, python -m unittest, Jest, Vitest, node --test, go test, cargo test, RSpec, Gradle,
Maven, dotnet test, swift test, PHPUnit, flutter test and dart test, `check` also makes sure the
tests a spec expects still exist.
For every runner it reports an `expect` that holds a test's duration, which only a run that
takes exactly as long would match.

## Documentation

The [docs](https://github.com/Marshal-GG/seeitfail/blob/main/docs/README.md) cover writing specs, each verdict, each test runner, running seeitfail in
CI, and how it compares with mutation testing tools. The [examples](https://github.com/Marshal-GG/seeitfail/blob/main/examples/README.md) folder has a
small working project for pytest, go test, cargo test, node --test, Jest, dart test, RSpec and
dotnet test.

## Licence

[Apache-2.0](https://github.com/Marshal-GG/seeitfail/blob/main/LICENSE). Copies must keep the [NOTICE](https://github.com/Marshal-GG/seeitfail/blob/main/NOTICE) file, and the licence gives no right
to the name seeitfail.
