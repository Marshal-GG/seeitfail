"""Trying a break that is in no spec yet, and writing the ones a test caught as a spec.

``from-commit`` and ``suggest`` find their breaks themselves.  Each is run
once, just as ``seeitfail run`` runs a mutation, and the lines its failing
tests printed become its ``expect`` texts, so the spec written from it asks
for the very failure its run showed.
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import re
import tempfile
from collections.abc import Sequence

from seeitfail import run, runners, spec
from seeitfail.spec import Mutation


@dataclasses.dataclass(frozen=True)
class Trial:
    """A mutation that ran once: its ``expect`` texts are the failures that run printed."""

    mutation: Mutation
    verdict: run.Verdict
    summary: str = ""
    """What the run said of itself: the tests that failed, or its error."""
    compiled: bool = True
    """False when the run says that the code did not compile, so that no test ran."""
    seconds: float = 0.0
    missing: frozenset[str] = frozenset()
    """The names its failing tests say are not there, when they say nothing else."""


def attempt(
    mutation: Mutation,
    root: pathlib.Path,
    *,
    names: Sequence[str] = (),
    timeout: float | None = None,
) -> Trial:
    """Run [mutation] once against its break, put the file back, and judge the run.

    With [names], only those tests' failures become ``expect`` texts.
    """
    ran = run.against(mutation, root, timeout=timeout)
    if isinstance(ran, str):
        return Trial(mutation, run.Verdict(run.SKIP, mutation.name, ran))
    outcome, started = ran
    runner = runners.kind(mutation.cmd)
    output = outcome.output
    verdict = run.judge(mutation, root, outcome, started)
    expect = expected(runner, output, names)
    if not expect and not names:
        # Failures read from JUnit reports, by the names the output shows too.
        expect = tuple(sorted({name for name in verdict.failures if name in output}))
    return Trial(
        dataclasses.replace(mutation, expect=expect),
        verdict,
        runners.why(mutation.cmd, outcome),
        compiled=not (
            runners.compile_error(runner, output) if runner else runners.any_compile_error(output)
        ),
        seconds=outcome.seconds,
        missing=runners.missing_names(runner, output),
    )


# What a runner prints around a failing test's name that changes from run to
# run: pytest's message, dart test's clock and counts, PHPUnit's number, and
# the durations ``runners.without_durations`` does not know.
_CLOCK = re.compile(r"^(?:\d+:)+\d+ \+\d+(?: ~\d+)?(?: -\d+)?: (?:.*?\.dart: )?")
_VARIANT = re.compile(r" \(variant: [^()]*\)$")
_CHANGING = {
    runners.PYTEST: re.compile(r" - .*"),
    runners.FLUTTER: _CLOCK,
    runners.DART: _CLOCK,
    runners.DOTNET: re.compile(r" \[[^\]]*\]$"),
    runners.SWIFT: re.compile(r" after [\d.]+ seconds.*"),
    runners.PHPUNIT: re.compile(r"^\d+\) "),
}
# What comes before a test's own name on the line node --test prints for its failure.
_NODE_MARK = re.compile(r"^(not ok|✖) (?:\d+ - )?")


def expect_text(runner: str, line: str) -> str:
    """A failing test's line, without what can change from run to run."""
    changing = _CHANGING.get(runner)
    line = changing.sub("", line.strip(), count=1) if changing else line
    return runners.without_durations(line).strip()


def expected(runner: str, output: str, names: Sequence[str]) -> tuple[str, ...]:
    """The ``expect`` texts for [output], one for each failing test among [names].

    A whole test file runs for Jest, Vitest and node --test, so a test the
    commit did not touch can fail too; with [names], only the commit's own
    tests count.  Without them every failing test does.  node --test prints
    the names of the tests that pass too, so its failure marker is a text of
    its own, as in a spec written by hand.  A text the output does not show
    word for word is left out: the next run would not show it either.
    """
    texts = set()
    for line in runners.failing_tests(runner, output):
        printed = runner or runners.printed_by(line)
        if names and not _named(printed, line, names):
            continue
        text = expect_text(printed, line)
        mark = _NODE_MARK.match(text) if printed == runners.NODE else None
        texts |= {mark[1], text[mark.end() :]} if mark else {text}
    return tuple(sorted(text for text in texts if text and text in output))


def _named(runner: str, line: str, names: Sequence[str]) -> bool:
    """Whether the failing test on [line] is one of [names].

    Jest, Vitest and node --test print the test's own name last, after its
    suites, and the whole name is compared: a test called ``caps`` is not the
    test ``caps the payment``.  pytest and go test run only the named tests,
    so any of their failures is one of them.
    """
    text = runners.without_durations(line).strip()
    if runner == runners.JEST:
        text = " \u203a " + text.removeprefix("● ")
        return any(text.endswith(f" \u203a {name.strip()}") for name in names)
    if runner == runners.VITEST:
        return any(text.endswith(f" > {name.strip()}") for name in names)
    if runner == runners.NODE:
        # The TAP that node prints puts a backslash before each of these.
        title = re.sub(r"\\([\\#])", r"\1", _NODE_MARK.sub("", text))
        return title in {name.strip() for name in names}
    if runner in (runners.DART, runners.FLUTTER):
        # The test's groups stand before its name, and flutter's variant of it after.
        title = _VARIANT.sub("", _CLOCK.sub("", text).removesuffix(" [E]"))
        return any(f" {title}".endswith(f" {name.strip()}") for name in names)
    if runner == runners.CARGO:
        # A name may be a module, or a test that runs once for each of its cases.
        if text.endswith(" --- FAILED"):
            path = text.removesuffix(" --- FAILED")
        else:
            path = text.removeprefix("test ").removesuffix(" ... FAILED")
        return any(f"{path}::".startswith(f"{name}::") for name in names)
    return any(name in text for name in names)


def render(about: str, mutations: Sequence[Mutation], *, as_json: bool = False) -> str:
    """The spec for [mutations] as text, or as JSON when asked or when text cannot hold it.

    A text spec is read back before it is used: code holding a line such as
    ``--- end`` would end its block early and come back changed, so that spec
    is written as JSON instead.
    """
    if not as_json:
        text = _text(about, mutations)
        if _reads_back(text, ".txt", mutations):
            return text
    data = {"about": about, "mutations": [_entry(m) for m in mutations]}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def needs_json(text: str) -> bool:
    """Whether [text], from ``render``, is a JSON spec."""
    return text.startswith("{")


def _text(about: str, mutations: Sequence[Mutation]) -> str:
    """[mutations] in the plain-text spec format."""
    lines = [f"about: {about}", ""]
    for mutation in mutations:
        words = mutation.cmd if isinstance(mutation.cmd, tuple) else (mutation.cmd,)
        lines += [f"=== {mutation.name}", f"file: {mutation.file}"]
        lines.append(f"cmd: {' '.join(_quoted(word) for word in words)}")
        lines += [f"expect: {text}" for text in mutation.expect]
        if mutation.cwd:
            lines.append(f"cwd: {mutation.cwd}")
        lines += ["--- old", mutation.old, "--- new", mutation.new, "--- end", ""]
    return "\n".join(lines)


def _quoted(word: str) -> str:
    if word and not re.search(r"""[\s'"]""", word):
        return word
    return "'" + word.replace("'", "'\"'\"'") + "'"


def _entry(mutation: Mutation) -> dict:
    entry: dict[str, object] = {
        "name": mutation.name,
        "file": mutation.file,
        "old": mutation.old,
        "new": mutation.new,
        "cmd": list(mutation.cmd) if isinstance(mutation.cmd, tuple) else mutation.cmd,
        "expect": list(mutation.expect),
    }
    if mutation.cwd:
        entry["cwd"] = mutation.cwd
    return entry


def _reads_back(text: str, suffix: str, mutations: Sequence[Mutation]) -> bool:
    """Whether [text], read as a spec, holds exactly [mutations]."""
    with tempfile.TemporaryDirectory(prefix="seeitfail-") as folder:
        path = pathlib.Path(folder) / f"spec{suffix}"
        path.write_text(text, encoding="utf-8", newline="")
        try:
            loaded = spec.load(path, pathlib.Path(folder))
        except spec.SpecError:
            return False
    return list(loaded.mutations) == list(mutations)
