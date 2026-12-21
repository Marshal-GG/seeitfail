# When code moves

A mutation matches exact text in a file. When that text changes, or moves to
another file, the mutation goes stale: it no longer applies, so it checks
nothing. Two commands keep specs up to date.

## check: what is stale now

```console
$ seeitfail check
STALE a refund needs approval: the "old" text is not in billing/refunds.py

3 of 4 mutations up to date
```

`check` runs nothing and takes seconds. For each mutation it makes sure that:

- the file exists, and the old text appears in it exactly once;
- for pytest, python -m unittest, Jest, Vitest, node --test, go test, cargo
  test, RSpec, Gradle, Maven, PHPUnit, dotnet test, swift test, flutter and
  dart: the tests named in `expect` still exist (see
  [test runners](03_test_runners.md));
- no `expect` text holds a test's duration, which changes from run to run.

Run it after editing code that specs point at, and in CI on every push. Add
`--verbose` to list every mutation, not only the stale ones.

## find: what a change will affect

Before you move code, list the mutations anchored in it:

```console
$ seeitfail find billing/refunds.py
seeitfail/billing.txt | line 12 | a refund needs approval
seeitfail/billing.txt | line 40 | a refund cannot exceed the payment
2 mutations anchored in billing/refunds.py
```

Add `--lines 30-60` to list only the mutations within those lines, for
instance before moving one function. A mutation whose text is no longer there
is listed too, as "no longer applies", and `find` then exits with status 1.

Before you rename or move a test file, list the mutations that run it:

```console
$ seeitfail find --runs tests/test_refunds.py
seeitfail/billing.txt | a refund needs approval
1 mutation runs tests/test_refunds.py
```

Paths are relative to the folder you run seeitfail from. `find` searches the
`seeitfail` folder, or the specs given with `--spec`.

## Updating a stale mutation

Open the spec, find the mutation by its name, and point its old text (or
`file`, or `expect`) at where the code is now. Then run that one mutation to
make sure it is still caught:

```sh
seeitfail run seeitfail/billing.txt --only "needs approval"
```
