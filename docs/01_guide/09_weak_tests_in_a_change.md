# Weak tests in a change

<!-- atlasx: describes src/seeitfail/suggest.py src/seeitfail/breaks.py src/seeitfail/diff.py
  src/seeitfail/touched.py src/seeitfail/trial.py -->

A test can run a line without checking what it does. `seeitfail suggest` finds
such lines in the code you have just changed. It breaks them, one small edit at
a time, runs your tests against each edit, and lists the edits no test noticed.

Here a change made refunds need approval from £5 on, and capped them at what
was paid:

```console
$ seeitfail suggest --cmd "pytest tests/test_refunds.py"
left alone tests/test_refunds.py: a test file
`pytest tests/test_refunds.py` runs once on the untouched code first
`pytest tests/test_refunds.py` passes on the untouched code, in 0.6 s; 9 edits to try, a run each: about 5.4 s
CAUGHT billing/refunds.py, line 12: the condition is never true: FAILED tests/test_refunds.py::test_refund_needs_approval - Failed: DID NOT RA...
MISSED billing/refunds.py, line 14: the condition is never true
CAUGHT billing/refunds.py, line 12: the condition is always true: FAILED tests/test_refunds.py::test_approved_refund - billing.refunds.RefundEr...
MISSED billing/refunds.py, line 12: without amount >= SMALL
CAUGHT billing/refunds.py, line 12: without not approved: FAILED tests/test_refunds.py::test_approved_refund - billing.refunds.RefundEr...
CAUGHT billing/refunds.py, line 10: False becomes True: FAILED tests/test_refunds.py::test_refund_needs_approval - Failed: DID NOT RA...

MISSED billing/refunds.py, line 12: no test fails without `amount >= SMALL`
    old |     if amount >= SMALL and not approved:
    new |     if not approved:

MISSED billing/refunds.py, line 14: no test fails when this condition is never true
    old |     if amount > paid:
        |         raise RefundError("more than was paid")
    new |     if False:
        |         raise RefundError("more than was paid")

4 of 6 edits caught, 2 missed
3 more edits not tried: a missed one covers what they change
```

The tests check the approval. They do not check that a small refund needs none,
or that a refund is capped at all.

## Which change it reads

| You type | It breaks |
|---|---|
| `seeitfail suggest --cmd CMD` | What you have not committed yet, new files included |
| `seeitfail suggest --since main --cmd CMD` | Everything since your branch left `main`, committed or not |
| `seeitfail suggest 966f50a --cmd CMD` | The lines one commit wrote, or a merge brought in, where they are now. A line changed again since then is left out. |

`--cmd` is the command that runs your tests, as you would type it in the folder
you are in. It runs once for each edit, so name the tests that cover the change
rather than the whole suite. A test that is not run cannot notice anything. With
pytest, `-x` saves time: one failing test is all an edit needs.

The command is one program and what it is given. It does not go through a
shell, so `&&`, a pipe or a variable set in front of it needs one:
`--cmd "sh -c 'cd web && npm test'"`, or a script. Windows has no `sh` of its
own: this works there only where something, such as Git, has put one on PATH.

## What it tries

Each edit takes away one thing a line does:

| Edit | Example | When no test notices |
|---|---|---|
| A condition is never true | `if amount > paid:` becomes `if False:` | Nothing checks what the branch or the guard does. |
| A condition is always true | `if amount > paid:` becomes `if True:` | Nothing checks what happens without it. |
| One side of an `and` or an `or` goes | `if a and b:` becomes `if a:` | No test needs that side. |
| A returned value is replaced | `return total` becomes `return None` | No test looks at what comes back. |
| A guard's exit goes | `raise RefundError()` becomes `pass` | Nothing checks that the code stops there. |
| A comparison is turned round | `days > 30` becomes `days <= 30` | No test depends on the answer. |
| `True` and `False` change places | `strict=True` becomes `strict=False` | No test depends on the value. |
| A limit moves by one | `days > 30` becomes `days >= 30` | No test tries the exact limit. |

It reads Python, JavaScript, TypeScript, Go, Rust, Java, Kotlin, C#, Swift,
Dart, Ruby, PHP, C and C++. Comments, strings, imports, assertions,
decorators and the types TypeScript declares are left alone. So are tests,
also those inside a Rust file of code, docs, generated code, links to other
files and files in any other language, and each file left alone is listed.

Where a compiler needs the condition itself, the edit keeps it: `if err != nil`
becomes `if err != nil && false` in Go, and `if (x is Card)` becomes
`if (x is Card && false)` in Dart. An edit the compiler will most likely
refuse is tried last.

A call, a sum or an assignment on a line of its own is not tried. When every
edit is caught, that says something about the lines that were tried, and nothing
about the others.

## What to do with a missed edit

Read each one as a question, not as a mark against your tests. There is no
score. Most often it shows a case no test tries: write that test and run the
command again.

Some you will leave as they are. A guard that only saves time, such as a cache,
changes nothing you can observe, so no test can notice it is gone.

If nearly everything is missed, look at `--cmd` first. It may not run the tests
for this code, or it may test a build made before the edit.

## What the words mean

- **CAUGHT**: a test failed, and the output names it.
- **MISSED**: the command passed with the code broken.
- **SKIP**: the edit proved nothing. The code no longer compiled, the command
  failed without naming a test, or the run hung and was stopped. An edit that
  stops the code compiling never counts as caught.

seeitfail recognises a failing test in the output of the
[runners it knows](03_test_runners.md), also behind another command such as
`make test`. For Rust it recognises both the usual failure line and the
`<path> --- FAILED` line from `cargo test --quiet`. When it recognises none, the edits that fail read SKIP. The missed
ones are still right.

## How many it tries

It tries 30 edits at most, the most telling first, and says how many it left.
`--limit 100` tries more. `--only billing/refunds.py` tries only the edits whose
name contains that text, such as a file, or a line of it:
`--only "refunds.py, line 12"`.

Once an edit is missed, whatever it covers is not tried: when no test notices
that a branch never runs, no test will notice a change inside it.

First of all the command runs once on the untouched code. It has to pass. That
run also says how long the edits will take: one run each, and longer in a
language where every edit has to be built first.

You can stop at any time with Ctrl+C. The file is put back, and what was found
so far is listed.

## Keeping what was caught

Add `--out seeitfail/refunds.txt` to write the edits a test caught as a
[spec](01_writing_specs.md), each with the failing tests it expects. `seeitfail
run` then proves them again whenever you like. Keep the few that guard something
you care about, and give them names that say what breaks.

A missed edit is never written: a spec for it would fail. Write the test first,
then run `suggest` again.

## Staying safe

An edit can switch off any check in the lines you changed, and your tests then
run without it. If a check keeps a test from doing harm, such as deleting files
outside a folder or calling a live service, that harm is done for real while the
check is off. Try such code where it cannot hurt anything, for example in a
container, or keep to other files with `--only`.

Your files are broken in place, one edit at a time, and put back byte for byte,
exactly as `seeitfail run` does it. The same rules hold
[while a run is going](../00_overview/01_how_it_works.md#while-a-run-is-going):
do not edit the files it breaks. After a crash or a `kill -9`,
[`seeitfail restore`](08_restoring_after_a_crash.md) puts the file back.

## Exit status

| Status | Meaning |
|---|---|
| 0 | No edit was missed, or there was nothing to try. |
| 1 | At least one was missed, or none could be judged. |
| 2 | seeitfail could not do its job: the command fails on the untouched code, for instance. |
| 130 | You stopped it. Every file was put back. |
