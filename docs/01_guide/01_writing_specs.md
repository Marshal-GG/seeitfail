# Writing specs

<!-- atlasx: describes src/seeitfail/spec.py src/seeitfail/convert.py -->

A spec is a file that lists mutations. Write it in plain text (`.txt`) or in
JSON (`.json`): both hold the same fields. Text is easier to write by hand,
because code goes in exactly as it is. JSON suits specs that a script writes.

Keep your specs in a folder named `seeitfail` at the top of your repository,
one file per area of your code, such as `seeitfail/billing.txt` and
`seeitfail/login.txt`. Commands with no spec named read that folder.

## A text spec

```text
about: Refunds: who may make one, and how much.

=== a refund needs approval
file: billing/refunds.py
cmd: pytest tests/test_refunds.py
expect: FAILED tests/test_refunds.py::test_refund_needs_approval
--- old
if not approved:
--- new
if False:
--- end

=== a refund cannot exceed the payment
file: billing/refunds.py
cmd: pytest tests/test_refunds.py
expect: FAILED tests/test_refunds.py::test_refund_capped_at_payment
note: Doubling the cap, rather than removing it, keeps the code valid.
--- old
if amount > paid:
--- new
if amount > paid * 2:
--- end
```

- Each mutation starts with `===` and its name, then its fields, then the
  old and new text between `--- old`, `--- new` and `--- end`.
- The text between the markers is taken exactly as it is: indentation,
  blank lines and all, over as many lines as you need. An empty new text
  deletes the old one.
- The markers must start at the beginning of a line. Code that contains a
  line reading exactly `--- new` or `--- end` has to go in a JSON spec.
- Fields for the whole spec, such as `about`, come before the first `===`.
- Elsewhere, blank lines and lines starting with `#` are ignored.
- `expect` may appear more than once: each line adds one text.

## The fields of a mutation

| Field | Required | What it is |
|---|---|---|
| `file` | yes | The file to change. |
| `cmd` | yes, or `shell` | The command that should notice. It is split into words, and the program runs directly, the same way on every system. Quotes group words. |
| `shell` | instead of `cmd` | A command line for the system shell: sh on Linux and macOS, cmd.exe on Windows. Use it for `&&`, pipes or `cd`. |
| `expect` | no | A text the command's output must show when it fails the right way, such as the name of the failing test. |
| `cwd` | no | The folder the command runs in. |
| `timeout` | no | Seconds the command may run, with or without the change. It replaces the limit described in [How it works](../00_overview/01_how_it_works.md). |
| `junit` | no | Where the command writes JUnit XML reports, as a pattern such as `build/test-results/**/*.xml`, below the folder the command runs in. The failing tests are then read from the reports. |
| `note` | no | Anything a person reading the spec should know. seeitfail ignores it. |
| `os` | no | The systems the mutation is for: one or more of `windows`, `linux` and `macos`. See [a mutation for one system](#a-mutation-for-one-system). |

The name, after `===`, describes the break. It must be unique within the spec.

## The fields of a spec

| Field | What it is |
|---|---|
| `about` | What the mutations in this spec protect. seeitfail ignores it. |
| `root` | The folder that `file` and `cwd` start from, such as `backend`. |
| `junit` | A `junit` pattern for every mutation in the spec that has none of its own. |
| `format` | The version of the spec format: `1`, the only one so far. |

seeitfail refuses a field it does not know, so a misspelt `expects` is caught
instead of silently ignored. A mistake in a text spec is reported with its
line number.

## A JSON spec

The first mutation above, in JSON:

```json
{
  "about": "Refunds: who may make one, and how much.",
  "mutations": [
    {
      "name": "a refund needs approval",
      "file": "billing/refunds.py",
      "old": "if not approved:",
      "new": "if False:",
      "cmd": ["pytest", "tests/test_refunds.py"],
      "expect": ["FAILED tests/test_refunds.py::test_refund_needs_approval"]
    }
  ]
}
```

- The fields are the same, and `name`, `old` and `new` are fields too.
- `cmd` as a list of words runs the program directly, like `cmd` in a text
  spec. `cmd` as a single string runs in the system shell, like `shell`.
- `expect` is a list. One string is read as a list of one.
- JSON needs a backslash before a double quote (`\"`), a backslash (`\\`) and
  a line break (`\n`). So this Python line:

  ```python
  raise ValueError("no refund\n")
  ```

  is written as `"raise ValueError(\"no refund\\n\")"`.

## Converting between JSON and plain text

`seeitfail convert` prints a `.json` spec in plain text, and a `.txt` spec in
JSON. `--out` writes it to a new file instead:

```sh
seeitfail convert seeitfail/refunds.json
seeitfail convert seeitfail/refunds.json --out seeitfail/refunds.txt
```

- The spec it reads stays as it is. Keep only one of the two in the
  `seeitfail` folder, or every mutation runs twice.
- The new spec is read back first, and must say exactly what the old one does.
  What plain text cannot hold, such as a line reading `--- end` in the code, is
  refused, with the mutation and the field it is in.
- JSON has no comments, so the ones in a text spec are left out, and `convert`
  says how many. A `note` keeps what they say.

## Where paths start

`root` starts at the project root, and `file` and `cwd` start at `root`. The
project root is, in order:

1. the folder given with `--root`;
2. the top of the git repository that holds the spec;
3. the folder you run seeitfail from.

A line break in the old or new text matches the file's own, so the same
spec works on files with LF or CRLF line breaks.

## A mutation for one system

Some guards exist on one system only, such as a check for a Windows path, and
their tests are skipped on the others. There, a mutation of one would read
MISSED. Name the systems it is for:

```text
=== a path on another drive is refused
file: backup/paths.py
cmd: pytest tests/test_paths.py
expect: FAILED tests/test_paths.py::test_another_drive_is_refused
os: windows
--- old
if path.drive != root.drive:
--- new
if False:
--- end
```

On any other system, `run` leaves it out and does not run its command. It
counts neither as caught nor against the run:

```console
SKIP a path on another drive is refused: for Windows only, and this is Linux

2 of 2 caught, 1 for another system
```

More than one is written `os: linux, macos`, or as a list in JSON. `check`
reads the mutation on every system.

## Choosing a good mutation

- **Break the smallest thing the guard depends on.** Turn a condition off
  (`if False:`), flip it, remove one call, or change a limit.
- **Keep the code valid.** A change that stops the code compiling proves
  nothing, and `expect` will report it as WRONG REASON. In Go, for instance,
  deleting the only use of a variable is a compile error: write `x && false`
  instead of `false`.
- **Always fill in `expect`.** It is what separates "the right test failed"
  from "something failed". The [test runners](03_test_runners.md) page shows
  what to write for each runner.
- **Choose a short old text.** One line is usually enough, as long as it
  appears only once. Shorter text breaks less often when nearby code changes.
- **Run only the tests that matter.** The command runs once per mutation, so
  a single test file is much faster than a whole suite.
- **Let Go's test cache answer the clean run.** Name the package
  (`go test ./billing -run ^TestRefund$`) and leave out `-count=1`, unless a
  test reads something the cache cannot see: a database, a network service,
  or a file read by a program the test starts. The broken run still runs
  every time, since the break changes what the test is built from or reads,
  but the clean run is answered from the cache when nothing has changed since
  it last passed.
- **Treat MISSED as a finding.** Either the test does not reach the guard, or
  the change was too weak to matter. Work out which before moving on.
