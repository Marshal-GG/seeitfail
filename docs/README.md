# Documentation

| Read | To learn |
|---|---|
| [How it works](00_overview/01_how_it_works.md) | What a run does, step by step, and the mistakes it refuses to count as a pass |
| [Compared with mutation testing](00_overview/02_compared_with_mutation_testing.md) | When to use seeitfail, and when a mutation testing tool |
| [Writing specs](01_guide/01_writing_specs.md) | The two spec formats, plain text and JSON, field by field, with examples |
| [Verdicts](01_guide/02_verdicts.md) | What each verdict means, and what to do about it |
| [Test runners](01_guide/03_test_runners.md) | What seeitfail knows about pytest, unittest, Jest, Vitest, node, bun, go, cargo, RSpec, flutter, dart, Gradle, Maven, dotnet, swift and PHPUnit |
| [Continuous integration](01_guide/04_continuous_integration.md) | Running seeitfail in GitHub Actions, as a pre-commit hook, or in any CI |
| [When code moves](01_guide/05_when_code_moves.md) | Keeping specs up to date with `check`, `check --fix` and `find` |
| [With a coding agent](01_guide/06_coding_agents.md) | The skill that teaches a coding agent to prove its tests can fail, and how to install it |
| [Specs from a fix](01_guide/07_specs_from_a_fix.md) | Writing the spec that keeps a bug fix guarded, from the commit that fixed it |
| [Restoring after a crash](01_guide/08_restoring_after_a_crash.md) | Putting back a file that a run killed outright left changed, with `restore` |
| [Weak tests in a change](01_guide/09_weak_tests_in_a_change.md) | Finding what your tests do not check in the lines you changed, with `suggest` |
| [Releasing](05_infrastructure/runbooks/01_releasing.md) | Publishing a new version (for maintainers) |
| [Roadmap](10_planning/01_roadmap.md) | What may come next |
| [Development](12_guidelines/01_development.md) | Working on seeitfail itself |
