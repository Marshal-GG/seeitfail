---
name: seeitfail
description: Prove that a test fails when the code it guards is broken, using seeitfail. Use after writing or changing a test, after fixing a bug and adding a test for it, before saying that tests pass, when asked whether the tests really catch a bug, and when the repository has a seeitfail folder and code its specs point at has changed. Covers writing a spec (one exact edit that breaks the code, the test command, and the failure it must show), running it, reading the verdict, and keeping specs up to date.
license: Apache-2.0
compatibility: Needs Python 3.11 or newer to run seeitfail. The tests can be in any language.
---

# seeitfail: see the test fail

A passing test proves nothing until you have seen it fail for the right reason. seeitfail makes one
exact edit that breaks the code, runs the command that should notice, checks that it failed the way
the spec says, and puts the file back byte for byte.

## When to use it

- You wrote or changed a test, or fixed a bug and added a test for it: prove the test fails when the
  fix is undone.
- You are about to tell the user that the tests pass after changing them.
- The user asks whether the tests really catch something.
- The repository has a `seeitfail` folder and you changed code that its specs point at: run
  `seeitfail check`.

## Running seeitfail

First check that it is installed: `seeitfail --version`. If the command is not found, stop. Tell
the user that seeitfail is not installed and how to install it (`pipx install seeitfail`,
`uv tool install seeitfail` or `pip install seeitfail`; it needs Python 3.11 or newer and nothing
else), and wait for them. Do not install it or fetch it from a package registry yourself, do not
look for it elsewhere, and do not imitate it by editing the code by hand: a break you make yourself
is not put back when something goes wrong.

## 1. Choose the break

Find the smallest edit that removes the behaviour the test guards, while the code still compiles:

- put back the line your fix replaced;
- turn a condition off (`if not approved:` becomes `if False:`), or flip it;
- remove one call, or change a limit (`amount > paid` becomes `amount > paid * 2`).

The old text must appear exactly once in the file. One short line is usually enough.

## 2. Write the spec

Keep specs in a `seeitfail` folder at the top of the repository, one file per area of the code,
such as `seeitfail/billing.txt`:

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

- `===` starts a mutation. Its name describes the break and must be unique in the file.
- The text between `--- old`, `--- new` and `--- end` is taken exactly as written: indentation,
  blank lines and all. The markers start at the beginning of a line.
- `cmd` runs the program directly. For `&&`, pipes or `cd`, write `shell:` instead. `cwd:` sets the
  folder the command runs in.
- Always write `expect`: the line the test runner prints for the failing test. Without it, any
  failure counts, even a syntax error.
- Run only the tests that matter, such as one test file: the command runs once for each mutation.

What to write for each runner:

| Runner | `cmd` | `expect` |
|---|---|---|
| pytest | `pytest tests/test_refunds.py` | `FAILED tests/test_refunds.py::test_refund_needs_approval` |
| python -m unittest | `python -m unittest tests.test_refunds` | `FAIL: test_needs_approval` |
| Jest | `npx jest tests/refund.test.js` | `● refund › needs approval` |
| Vitest | `npx vitest run refunds.spec.mjs` | `FAIL  refunds.spec.mjs > refund > needs approval` |
| node --test | `node --test --test-reporter=tap test/refunds.test.js` | two lines: `not ok` and `a refund needs approval` |
| bun test | `bun test test/refunds.test.ts` | `(fail) a refund needs approval` |
| go test | `go test -run ^TestRefundNeedsApproval$ ./billing/` | `--- FAIL: TestRefundNeedsApproval` |
| cargo test | `cargo test refund_needs_approval` | `test tests::refund_needs_approval ... FAILED` |
| RSpec | `bundle exec rspec spec/refund_spec.rb` | `rspec ./spec/refund_spec.rb:4 # refund needs approval` |
| flutter test, dart test | `flutter test -r expanded test/refund_test.dart` | `a refund needs approval [E]` |
| Gradle | `./gradlew test --tests RefundTest` | `RefundTest > needsApproval` |
| Maven | `./mvnw test -Dtest=RefundTest` | `needsApproval` |
| dotnet test | `dotnet test` | `Failed Refunds.Tests.RefundTest.NeedsApproval` |
| swift test | `swift test` | `Test Case 'RefundTests.testNeedsApproval' failed` |
| PHPUnit | `vendor/bin/phpunit tests/RefundTest.php` | `Tests\RefundTest::testNeedsApproval` |

Any other command is judged by its exit code, and `expect` by the text its failure prints.

## 3. Run it

```sh
seeitfail run seeitfail/billing.txt --only "needs approval"
```

seeitfail first runs the command on the untouched code, because a test that already fails proves
nothing. Then it makes the edit, runs the command again, and puts the file back. Leave the file
alone while it runs, and do not undo the edit yourself: seeitfail restores the file even when it is
stopped halfway.

## 4. Read the verdict

| Verdict | What it means, and what to do |
|---|---|
| CAUGHT | The command failed the way `expect` says. Keep the spec, and commit it with the test. |
| MISSED | The command passed with the code broken: the test does not check this. Strengthen the test so that it checks the outcome, and run again. Do not weaken the spec. |
| WRONG REASON | The command failed, but without the expected text. Usually the edit stopped the code compiling, or another test failed. Make the edit smaller and valid, or correct a mistyped `expect`. Never loosen `expect` to match a different failure. |
| SKIP | Nothing was proved, and the line says why: the old text was not found or is not unique, the command did not start, it failed even without the edit (fix that first), or it hung. |
| UNRESTORED | The command still fails after the code was put back, so something it built holds the change. Clean the build output and run again. |

`seeitfail run` exits with 0 when every mutation is CAUGHT, 1 when one is not, 2 when it could not
do its job (a mistake in a spec, for instance), and 130 when it is stopped.

## Keep specs up to date

- After changing code that a spec points at, run `seeitfail check`. It runs nothing and takes
  seconds. For a STALE mutation, point its old text, `file` or `expect` at where the code is now,
  then run that one mutation with `--only`.
- Before moving code, `seeitfail find billing/refunds.py` lists the mutations anchored in it. Before
  renaming a test file, `seeitfail find --runs tests/test_refunds.py` lists the mutations that run
  it.
- Never delete or weaken a spec to get a passing run, and never change a test so that a spec stops
  catching it. If a spec looks wrong, tell the user.

## Tell the user

Give each mutation's name and verdict as seeitfail printed them. Say that a test catches the break
only when the verdict is CAUGHT: MISSED, WRONG REASON and SKIP are findings to report, not passes.

## More

- [Writing specs](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/01_writing_specs.md): every field, and the JSON format
- [Test runners](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/03_test_runners.md): what seeitfail knows about each one
- [Verdicts](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/02_verdicts.md)
- [In CI](https://github.com/Marshal-GG/seeitfail/blob/main/docs/01_guide/04_continuous_integration.md): `seeitfail check` on every push
