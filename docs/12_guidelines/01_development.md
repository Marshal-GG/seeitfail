# Development

## Setting up

You need Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/) or pip.

```sh
uv venv
uv pip install -e . --group dev
```

With pip, `python -m pip install -e . --group dev` (pip 25.1 or newer).

## Checks

```sh
pytest                  # the tests
ruff check              # lint
ruff format --check     # formatting; `ruff format` fixes it
seeitfail check         # seeitfail's own mutations still match the code
seeitfail run           # and each is caught (a few minutes)
```

CI runs all of them on Linux, Windows and macOS.

## seeitfail checks itself

The `seeitfail` folder at the top of this repository holds mutations for
seeitfail's own guards: each breaks one, and names the test that must fail.
When you add a guard, add its test, and a mutation that proves the test
catches it. Run that mutation with `--only` before you open a pull request.

## The wiki

The [wiki](https://github.com/Marshal-GG/seeitfail/wiki) is made from `docs/`
by `scripts/wiki.py`, and the Wiki workflow publishes it each time `docs/`
changes on `main`. Change a page by changing its file here: anything written
in the wiki itself is replaced at the next publish. `tests/test_wiki.py`
builds it on every run, so a broken link, or a doc the index leaves out,
fails CI before it reaches the wiki.

## The skill for coding agents

`plugin/` is a Claude Code plugin: `plugin/skills/seeitfail/SKILL.md` teaches
coding agents to use seeitfail, and `plugin/.claude-plugin/` holds its manifest
and icon. `.claude-plugin/marketplace.json` makes the repository a marketplace
for it. The plugin folder holds only Markdown, JSON and PNG files, which is what
Claude's plugin directory takes from anyone. `tests/test_skill.py` holds the
skill to the code: every command
and option it shows exists, its example spec parses, its runner lines match the
[test runners](../01_guide/03_test_runners.md) guide, and it explains every
verdict. Agents read the skill from `main`, while the seeitfail they run is
the release the user installed, so describe a new option in the skill only once
it is released. The directory refuses a plugin that has the agent fetch and run
a package itself, so the skill asks the user to install seeitfail, and the tests
fail if it ever says `uvx`, `pipx run` or `npx` before `seeitfail`. `claude plugin validate .` checks the manifests.

## Rules for the code

- **No dependencies.** seeitfail uses only the Python standard library, so it
  installs anywhere and never conflicts with the project it checks.
- **Never report a pass that proves nothing.** When in doubt, a run is SKIP
  or WRONG REASON, not CAUGHT.
- **Every file is put back, whatever happens.** Any change to how files are
  changed or restored needs a test for the failure case.
- **Messages are for the person running the command.** Say what happened and
  what it means, in plain words, in one line where you can.
- **Comments say why.** The code says what.

## Adding a test runner

Everything seeitfail knows about runners is in `src/seeitfail/runners.py`:

1. Add a name for the runner, and teach `kind()` to recognise its command.
2. In `_FAILURE_LINE`, say which output lines report a failing test.
3. If it has a recognisable compile error, add it to `_COMPILE_ERROR`.
4. Optionally, add a `<runner>_stale_names()` check that reads its test files,
   and call it from `check.problems()`.
5. Add tests built from the runner's real output, and a section to
   `docs/01_guide/03_test_runners.md`.

One runner per pull request keeps the review short.
