# When code moves

<!-- atlasx: describes src/seeitfail/check.py src/seeitfail/reanchor.py src/seeitfail/rewrite.py
  src/seeitfail/find.py -->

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
- if `cwd` is set, that folder exists under the spec's root;
- for pytest, python -m unittest, Jest, Vitest, node --test, go test, cargo
  test, RSpec, Gradle, Maven, PHPUnit, dotnet test, swift test, flutter and
  dart: the tests named in `expect` still exist (see
  [test runners](03_test_runners.md));
- no `expect` text holds a test's duration, which changes from run to run.

Run it after editing code that specs point at, and in CI on every push. Add
`--verbose` to list every mutation, not only the stale ones.

## When the old text has moved

Often the code is still there: moved into a function, re-indented, or with a
name in it changed. When a mutation's old text is no longer in its file,
`check` looks for the closest match in that file, line by line, and offers the
mutation as it would fit the code now, with the new text changed the same way:

```console
$ seeitfail check
STALE a refund needs approval: the "old" text is not in billing/refunds.py
  it moved to line 14 (94% alike); this mutation would fit it, unproved until it runs:
    old |         if not approved:
        |             raise RefundError("needs approval")
    new |         if False:
        |             raise RefundError("needs approval")

1 mutation offered; check --fix writes it into the specs

2 of 3 mutations up to date
```

A match is offered only when:

- it is at least 85% alike, as Python's `difflib` measures it. On
  seeitfail's own history, every line that only moved scored 87% or more;
- no other place in the file matches about as well (within 2 points). When
  two do, neither is offered, and `check` says which lines they are;
- the text the mutation changes is still there. When the code changed in
  the very place the mutation edits, nothing is offered, and `check` says so.

Code that was deleted can leave a look-alike behind, such as one of a list of
similar calls, and a look-alike can score as high as a real move. Read each
offer before you keep it.

`check --fix` writes the offered mutations into their specs. It replaces only
their old and new texts, and leaves the rest of each file as it was, byte for
byte: its layout, its comments and its line breaks. It then reads the spec
back, and puts it back as it was if it does not read as the same spec with
only those texts changed.

An offered mutation is unproved until it runs: the test it names may no
longer notice the break at its new place. `check --fix` lists the command
that runs each one:

```console
$ seeitfail check --fix
...
Fixed 1 mutation in the specs; unproved until it runs:
  seeitfail run seeitfail/billing.txt --only "a refund needs approval"
```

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

When `check` offers nothing, or the code moved to another file, open the
spec, find the mutation by its name, and point its old text (or `file`, or
`expect`) at where the code is now. Then run that one mutation to make sure it
is still caught:

```sh
seeitfail run seeitfail/billing.txt --only "needs approval"
```
