# Continuous integration

There are two ways to use seeitfail in CI:

- **`seeitfail check`** on every push. It runs nothing and takes seconds. It
  fails when a change to the code has made a spec stale, so specs are fixed
  in the same change that broke them.
- **`seeitfail run`** now and then, or when tests change. It runs your tests
  once per mutation, so it takes as long as that.

## GitHub Actions

```yaml
jobs:
  seeitfail:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: Marshal-GG/seeitfail@v2027.1.0
        with:
          command: check
```

| Input | Default | What it is |
|---|---|---|
| `command` | `check` | `check`, or `run` to break the code and run the tests |
| `specs` | the `seeitfail` folder | Spec files, folders or patterns, separated by spaces |
| `version` | the action's own version | The seeitfail version to install |

For `run`, set up your project first, in earlier steps, so that the commands
in your specs work. The action installs seeitfail with pipx, which GitHub's
runners already have.

When GitHub sets `GITHUB_STEP_SUMMARY`, `seeitfail run` appends a Markdown table
of the mutations it did not catch (spec, name, verdict and reason) and the closing
count to the job's summary. If every mutation was caught, only the count is added.
The step log and exit status stay the same. Outside Actions the report is unchanged
when this variable is not set.

## pre-commit

```yaml
repos:
  - repo: https://github.com/Marshal-GG/seeitfail
    rev: v2027.1.0
    hooks:
      - id: seeitfail-check
```

The hook runs `seeitfail check` before each commit.

## Any other CI

```sh
pipx run seeitfail check
```

Or install it with `pip install seeitfail` and run `seeitfail check`. The
[exit status](02_verdicts.md#exit-status) is 0 only when everything passed.

## Cancelled jobs

When a CI service cancels a job, it usually sends SIGTERM. seeitfail treats
it like Ctrl+C and puts the file back before it exits. On a service that ends
the job without warning, the working copy may be left with a mutation, but
CI throws its working copy away anyway.
