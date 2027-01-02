# How it works

<!-- atlasx: describes src/seeitfail/run.py src/seeitfail/edit.py src/seeitfail/process.py -->

A mutation is one deliberate break in your code: a piece of text replaced by
another. A spec file lists mutations, and for each one the command that should
notice it. `seeitfail run` goes through them like this.

## A run, step by step

1. **Every spec is read and checked first.** A mistake in any of them, such as a
   misspelt field, stops the run before anything changes. A mutation that is
   only for another system is left out.
2. **Each command runs once with nothing changed.** It must pass. A command
   that already fails would make every mutation look caught, so its mutations
   are skipped instead.
3. **Each mutation, one at a time:**
   1. The old text must appear in the file exactly once.
   2. A copy of the file goes to your temp folder, with a record of where it
      belongs. While the run goes on it holds that record, so another run can
      tell a file in use from one that was left behind.
   3. The change is written, and the command runs.
   4. The file is put back and read again, to check that every byte matches.
      The copy is deleted only then. If something else saved the file while
      the command ran (an editor, a formatter, another program), the file is
      left as it is, so that edit is not lost, and the run stops and says
      where the copy of the original is.
   5. The run is judged: CAUGHT, MISSED, WRONG REASON or SKIP.
4. **Each command that could hold a build runs once more**, on the restored
   code. It must pass again. This rebuilds anything the command builds, and
   proves the restore worked. If it fails, the run reports UNRESTORED. A test
   runner that keeps nothing built from your code, started directly, is left
   out: `pytest`, `python -m pytest`, `go test`, `node --test`, and `jest` or
   `vitest`, by name or through `npx`. Step 3.4 has already proved its files
   are back. pytest's list of last failures, which `--lf` reads, then still
   names the tests a break failed, until they next run.

The [verdicts](../01_guide/02_verdicts.md) page explains each result.

## What it refuses to count as a pass

Each of these looks like a test catching the change when it did not, and
seeitfail reports it as something else:

- **A command that did not start.** A missing program exits with an error,
  just like a failing test. seeitfail reports SKIP. A shell says so on its
  first line, and only that one is read for it: a test that fails with
  "command not found" further down did run.
- **A command that was already failing.** Found by the clean run in step 2.
- **A change that stops the code compiling.** Every test fails, which proves
  nothing about the one that matters. Name the expected failure in `expect`,
  and such a run reads WRONG REASON.
- **A run that hangs.** A hang is not a failing test. A mutated run gets five
  times as long as its clean run, and at least five minutes. It is then
  stopped together with every process it started, and reported as SKIP.
- **A file left changed.** Covered by steps 3.2 and 3.4. Stopping a run with
  Ctrl+C, or a CI service cancelling it, still puts the file back. What no
  program can act on, a kill or a power cut, leaves the record of step 3.2:
  [`seeitfail restore`](../01_guide/08_restoring_after_a_crash.md) puts the
  file back from it.
- **A build left changed.** Covered by step 4.
- **Cached Python bytecode.** The commands run with Python's bytecode cache
  turned off. A change and its restore can happen within the same second and
  leave the file the same size, and Python would then keep loading the
  changed code.

## While a run is going

seeitfail changes files in your working copy. While it runs:

- Do not edit the files it mutates, or run formatters, file watchers or hot
  reload on them. They would see the broken code, and could save it.
- Do not run two seeitfail runs, or other test runs, in the same working
  copy. Each would test the other's broken code. Use a second checkout, or a
  `git worktree`, for anything that must run at the same time.
