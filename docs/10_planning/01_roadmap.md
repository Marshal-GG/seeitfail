# Roadmap

Ideas for what comes next, roughly in order. None of them is promised.

- **Specs from a fix.** `seeitfail from-commit <sha>` would turn a bug fix into
  a spec: the break is the fix undone, and the expected failure is the new
  test's. Writing a spec would then cost next to nothing.
- **Re-anchoring.** When `check` finds a stale spec, show where its old text
  moved and offer the updated spec, so fixing it is cheaper than deleting it.
- **More test runners.** Jest, Vitest, cargo test, RSpec and Maven came in
  2026.12.2, and dotnet test and swift test since. PHPUnit, python -m unittest
  and Mocha are open issues, and so is a check, for node --test, RSpec, Gradle
  and Maven, that the tests a spec expects still exist.
- **Mutations for one operating system.** A field that runs a mutation only
  on Windows, Linux or macOS, for guards that exist on one of them.
- **Converting a spec** from JSON to plain text, and back.
- **Restoring after a crash.** A command that finds the copies a killed run
  left in the temp folder and puts them back.
- **Suggested mutations.** Given a change to the code, propose mutations for
  the guards it touches.
