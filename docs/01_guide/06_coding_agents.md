# With a coding agent

seeitfail comes with a skill for coding agents. It teaches the agent to prove
that a test can fail: after it writes a test or fixes a bug, the agent writes a
spec, runs it, reads the verdict and tells you what it found. A MISSED is
reported as a finding, never as a pass.

## Claude Code

The repository is also a Claude Code plugin:

```sh
claude plugin marketplace add Marshal-GG/seeitfail
claude plugin install seeitfail@seeitfail
```

## Other agents

The skill is a plain `SKILL.md` in the open Agent Skills format, in
[`plugin/skills/seeitfail`](../../plugin/skills/seeitfail/SKILL.md). Agents that
read that format can install it with:

```sh
npx skills add Marshal-GG/seeitfail
```

You can also copy the `plugin/skills/seeitfail` folder into the folder your
agent reads skills from.

## What it does

The agent turns to the skill by itself when it fits: after it writes or
changes a test, after it fixes a bug, before it says the tests pass, and when
you ask whether a test really catches something. You can also ask for it by
name.

Asked "I added a cap to refund() so nobody can refund more than was paid, and
a test for it. Can you check that the test really catches the cap?", an agent
with the skill:

1. wrote `seeitfail/billing.txt`, which breaks the cap (`amount > paid` became
   `amount > paid * 2`) and names the test that must fail;
2. ran it, got MISSED, and explained why: the test only tried a refund below
   the cap;
3. added a refund above the cap to the test, ran the spec again, and got
   CAUGHT.

The spec stays in your repository, so the proof can run again in
[continuous integration](04_continuous_integration.md).

The skill needs seeitfail installed, with Python 3.11 or newer:
`pipx install seeitfail`. When it is not, the agent asks you to install it, and
installs nothing itself.

## Privacy

The skill and seeitfail collect nothing and send nothing. seeitfail runs on
your computer: it changes only the files your specs name, runs the commands
they give, and puts each file back. The skill installs nothing: you install
seeitfail yourself, from PyPI.
