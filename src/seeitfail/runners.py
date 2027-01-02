"""What each test runner prints when a test fails, and what can be checked without running it.

Telling a test's failure apart from any other failure is the hard part of a
mutation check: a mutation that stops the code compiling fails every test,
and proves nothing about the one that matters.  Each runner reports
failures in its own way, and this module knows the ones named below.  Any
other command still works: it is judged by its exit code and by the texts
its mutation expects.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import glob
import json
import os
import pathlib
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Sequence

from seeitfail import process, rust
from seeitfail.spec import Mutation, split_command

FLUTTER = "flutter test"
DART = "dart test"
PYTEST = "pytest"
UNITTEST = "unittest"
GO = "go test"
NODE = "node --test"
BUN = "bun test"
GRADLE = "gradle"
JEST = "jest"
VITEST = "vitest"
CARGO = "cargo test"
RSPEC = "rspec"
MAVEN = "maven"
DOTNET = "dotnet test"
SWIFT = "swift test"
PHPUNIT = "phpunit"

# Where Gradle and Maven write their JUnit XML reports, below the folder they run in.
GRADLE_REPORTS = "**/build/test-results/**/*.xml"
MAVEN_REPORTS = "**/target/surefire-reports/*.xml"
DEFAULT_REPORTS: dict[str, str] = {
    GRADLE: GRADLE_REPORTS,
    MAVEN: MAVEN_REPORTS,
}

# Node's test runner marks a failing test's line with one of these.
FAILURE_MARKERS = ("not ok", "✖")

# What cargo test --quiet prints for a failing test, or for an example in the documentation, which
# is named by its file, its item and its line.
_CARGO_TERSE = re.compile(r"(?:(?P<path>\S+)|\S+ - (?:\S.* )?\(line \d+\)) --- FAILED")
_SWIFT_XCTEST_FAILURE = re.compile(r"^\s*Test Case '.+' failed \([^)]+\)\.$")
_SWIFT_TESTING_FAILURE = re.compile(r"^\s*✘ Test .+ failed after .+\.$")
_PHPUNIT_FAILURE = re.compile(
    r"^\s*\d+\)\s+[\w\\]+::\w+"
    r'(?: with data set (?:#\d+|".*")(?: \(.*\))?|(?:#\d+|@.+) with data \(.*\))?\s*$'
)

# The lines dart test and node --test print for a test file that stopped
# before its tests ran, and the heading node gives its failures: no tests.
_DART_LOADING = re.compile(r": loading .+\.dart \[E\]")
_NODE_NO_TEST = re.compile(
    r"\s*(?:✖ failing tests:|(?:not ok \d+ - |✖ )\S+\.[cm]?[jt]sx?(?: \([\d.]+ms\))?)\s*$"
)

# With colour on, bun writes ✗ for (fail).  Other programs do too, such as a build that failed, so
# that line counts only with the time a test of bun's took at its end.
_BUN_FAILURE = re.compile(r"^\s*(?:\(fail\) \S|✗ \S.* \[\d+\.\d\dms\]$)")

# A line that reports a failing test, for each runner.
_FAILURE_LINE: dict[str, Callable[[str], bool]] = {
    FLUTTER: lambda line: "[E]" in line and not _DART_LOADING.search(line),
    DART: lambda line: "[E]" in line and not _DART_LOADING.search(line),
    # A subtest's line begins SUBFAILED, or SUBFAIL, with what sets it apart after it.  A name
    # does not begin with a bracket: unittest's summary, ``FAILED (errors=1)``, is no test.
    PYTEST: lambda line: re.match(r"(?:FAILED|ERROR|SUBFAIL(?:ED)?\b.*?) [^\s(]", line) is not None,
    UNITTEST: lambda line: (
        line.startswith(("FAIL: ", "ERROR: "))
        and "(unittest.loader._FailedTest" not in line
        and not re.match(r"ERROR: (?:setUp|tearDown)(?:Class|Module) \(", line)
    ),
    GO: lambda line: line.lstrip().startswith("--- FAIL:"),
    NODE: lambda line: (
        line.lstrip().startswith(("not ok ", "✖ ")) and not _NODE_NO_TEST.match(line)
    ),
    BUN: lambda line: _BUN_FAILURE.match(line) is not None,
    JEST: lambda line: line.lstrip().startswith("● ") and "Test suite failed to run" not in line,
    VITEST: lambda line: line.lstrip().startswith("FAIL ") and " > " in line,
    CARGO: lambda line: (
        (line.lstrip().startswith("test ") and line.rstrip().endswith(" ... FAILED"))
        or _CARGO_TERSE.fullmatch(line.strip()) is not None
    ),
    RSPEC: lambda line: line.lstrip().startswith("rspec ") and " # " in line,
    DOTNET: lambda line: re.match(r"^\s*Failed .+ \[[^\]]+\]$", line) is not None,
    SWIFT: lambda line: (
        _SWIFT_XCTEST_FAILURE.match(line) is not None
        or _SWIFT_TESTING_FAILURE.match(line) is not None
    ),
    PHPUNIT: lambda line: _PHPUNIT_FAILURE.match(line) is not None,
}

# What a runner prints when the code did not compile, so that no test ran.
_COMPILE_ERROR = {
    FLUTTER: re.compile(r'^\s*Failed to load "', re.M),
    DART: re.compile(r'^\s*Failed to load "', re.M),
    # Node names its version last when a test file ends before its tests can run.
    NODE: re.compile(r"^(?:# )?Node\.js v\d", re.M),
    BUN: re.compile(r"^# Unhandled error between tests$", re.M),
    GRADLE: re.compile(r"> Task \S*:compile\S* FAILED|Execution failed for task '\S*:compile\S*'"),
    GO: re.compile(r"\[(?:build|setup) failed\]"),
    PYTEST: re.compile(r"ERROR collecting |^ImportError while loading conftest", re.M),
    UNITTEST: re.compile(r"^ImportError: Failed to import test module:", re.MULTILINE),
    JEST: re.compile(r"Test suite failed to run"),
    # Under the name of a file, that is: a failing test can print a SyntaxError of its own.
    VITEST: re.compile(
        r"^\s*FAIL\s[^\n]*\[ [^\n]* \]\s*\n[^\n]*"
        r"(?:Transform failed with|Failed to parse source|\bSyntaxError:|Parse failure)",
        re.M,
    ),
    CARGO: re.compile(r"error: could not compile"),
    RSPEC: re.compile(r"An error occurred while loading"),
    MAVEN: re.compile(r"COMPILATION ERROR"),
    DOTNET: re.compile(r"\berror CS\d+:"),
    SWIFT: re.compile(r"error: (?:emit-module command failed|compile command failed)"),
    PHPUNIT: re.compile(r"(?m)^\s*(?:ParseError|Fatal error):"),
}


# The runners that keep nothing built from the code between runs.  Started
# directly, such a command is proved restored by the file reading back byte
# for byte.  A launcher in front (uv run, npm run, make) may build on the
# way, and RSpec's usual loader, bootsnap, caches compiled code by the
# file's size and its time to the second, so those run again.
_NOTHING_KEPT = frozenset({PYTEST, GO, NODE, JEST, VITEST})
# Launchers that start a package's own program, never one of its scripts.
_LAUNCHERS = frozenset({"npx", "pnpx", "bunx"})
_PYTHON = re.compile(r"(?:python|pypy)[\d.]*|py")


def builds(cmd: str | Sequence[str]) -> bool:
    """Whether [cmd] builds the code before it tests it, so a run after an edit takes longer."""
    return kind(cmd) in (GO, CARGO, DART, FLUTTER, GRADLE, MAVEN, DOTNET, SWIFT)


def restore_run_needed(cmd: str | Sequence[str]) -> bool:
    """Whether [cmd] must run once more on the restored code to prove the restore.

    Only a runner that keeps nothing built from the code, started directly,
    is proved restored by the file reading back byte for byte: ``pytest`` or
    ``python -m pytest``, ``go test``, ``node --test``, and ``jest`` or
    ``vitest``, by name or through ``npx``.  Anything else, a shell command,
    a launcher that may build first, a runner that builds or a command this
    module does not know, may still hold a build of the broken code, so it
    runs again.
    """
    runner = kind(cmd)
    if isinstance(cmd, str) or runner not in _NOTHING_KEPT:
        return True
    found = [_program(word) for word in cmd]
    if runner == PYTEST:
        if _PYTHON.fullmatch(found[0]) and found[1:2] == ["-m"]:
            found = found[2:]
        return found[:1] not in (["pytest"], ["py.test"])
    if runner == GO:
        return found[:2] != ["go", "test"]
    if runner == NODE:
        options = found[1 : found.index("--test")]
        return found[0] != "node" or not all(word.startswith("-") for word in options)
    if found[0] in _LAUNCHERS:
        found = found[1:]
    return found[:1] != [runner]


def words(cmd: str | Sequence[str]) -> list[str]:
    """A command's words, for reading it; for ``sh -c "..."``, the words of its script.

    The words are only read, never run, so a quote that is never closed is
    read as part of a word.
    """
    if isinstance(cmd, str):
        try:
            parts = split_command(cmd)
        except ValueError:
            parts = cmd.split()
    else:
        parts = list(cmd)
    if len(parts) > 2 and _program(parts[0]) in ("sh", "bash") and parts[1] == "-c":
        return words(parts[2])
    return parts


def kind(cmd: str | Sequence[str]) -> str:
    """The test runner that [cmd] runs, or an empty string for one this module does not know."""
    found = words(cmd)
    programs = {_program(word) for word in found}
    if "test" in programs and "flutter" in programs:
        return FLUTTER
    if "test" in programs and "dart" in programs:
        return DART
    if found and _PYTHON.fullmatch(_program(found[0])) and found[1:3] == ["-m", "unittest"]:
        return UNITTEST
    if "pytest" in programs:
        return PYTEST
    if "test" in programs and "go" in programs:
        return GO
    if "node" in programs and "--test" in found:
        return NODE
    if any(
        _program(word) == "bun" and found[index + 1] == "test"
        for index, word in enumerate(found[:-1])
    ):
        return BUN
    if programs & {"gradlew", "gradle"}:
        return GRADLE
    if "jest" in programs:
        return JEST
    if "vitest" in programs:
        return VITEST
    if "test" in programs and "cargo" in programs:
        return CARGO
    if "test" in programs and "dotnet" in programs:
        return DOTNET
    if "test" in programs and "swift" in programs:
        return SWIFT
    if "rspec" in programs:
        return RSPEC
    if programs & {"mvn", "mvnw"}:
        return MAVEN
    if "phpunit" in programs:
        return PHPUNIT
    return ""


def failing_tests(runner: str, output: str) -> list[str]:
    """The lines of [output] that report a failing test.

    For a command this module does not know, any line that any known runner
    would print for a failure.
    """
    if runner == GO:
        output = _go_text(output)
    checks = [_FAILURE_LINE[runner]] if runner in _FAILURE_LINE else list(_FAILURE_LINE.values())
    lines = [line.strip() for line in output.splitlines() if any(check(line) for check in checks)]
    if runner == BUN:
        # Keep the failure marker and name, not Bun's changing elapsed time.
        return [without_durations(line).strip() for line in lines]
    return lines


def _go_text(output: str) -> str:
    """What go test printed, taken out of the events that ``-json`` wraps each line in."""
    lines = []
    for line in output.splitlines():
        if line.startswith("{"):
            with contextlib.suppress(ValueError):
                line = json.loads(line).get("Output", "").rstrip("\n")
        lines.append(line)
    return "\n".join(lines)


# How go test ends a package some test of which ran and passed; with -json it
# leaves out that none ran, and names each test that did instead.
_GO_PASSED = re.compile(r"^ok\s(?!.*\[no tests to run\])", re.M)
_GO_STARTED = re.compile(r"^=== RUN ", re.M)


def go_ran_a_test(output: str) -> bool:
    """Whether a go test run that passed, and printed [output], ran any test."""
    text = _go_text(output)
    return (_GO_PASSED if text == "\n".join(output.splitlines()) else _GO_STARTED).search(
        text
    ) is not None


_CARGO_PASSED = re.compile(r"^test result: ok\. [1-9]\d* passed", re.M)


def ran_a_test(cmd: str | Sequence[str], output: str) -> bool:
    """Whether [cmd], which passed and printed [output], ran any test, where that can be told.

    go test and cargo test pass when they find none; the others say so by failing.
    """
    runner = kind(cmd)
    if runner == GO:
        return go_ran_a_test(output)
    return runner != CARGO or _CARGO_PASSED.search(output) is not None


def printed_by(line: str) -> str:
    """The runner that reports a failing test the way [line] does; an empty string for none."""
    return next((runner for runner, check in _FAILURE_LINE.items() if check(line)), "")


def junit_failures(pattern: str, base: pathlib.Path, since: float) -> list[str] | None:
    """The failing tests in the JUnit XML reports below [base] written since [since].

    None when no report was written at all, which means the run failed
    before any test ran.
    """
    reports = [
        base / name
        for name in glob.glob(pattern, root_dir=base, recursive=True)
        if os.path.getmtime(base / name) >= since
    ]
    if not reports:
        return None
    failures: list[str] = []
    for report in reports:
        try:
            tree = ElementTree.parse(report)
        except (ElementTree.ParseError, OSError):
            # A report cut short, by a crash for instance, cannot be read;
            # the other reports still count.
            continue
        for case in tree.iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                failures.append(case.get("name") or "(a test with no name)")
    return failures


def compile_error(runner: str, output: str) -> bool:
    """Whether [output] says the code did not compile, so that no test ran."""
    pattern = _COMPILE_ERROR.get(runner)
    return bool(pattern and pattern.search(output))


def any_compile_error(output: str) -> bool:
    """Whether [output] holds any known runner's compile error, for a command not recognised."""
    return any(pattern.search(output) for pattern in _COMPILE_ERROR.values())


# The first thing a run that ended before its tests has to say, for most programs.
# node --test puts a "#" before what a test file printed, and says "test failed" of the file.
_ERROR_LINE = re.compile(
    r"^\s*(?:E\s+|# )?((?!error: 'test failed')"
    r"(?:[\w.]*(?:Error|Exception)|error|fatal|panic)\b.*\S)",
    re.M,
)
_NODE_FILE = re.compile(r"^(?:not ok \d+ - |✖ )(\S+\.[cm]?[jt]sx?)\b", re.M)
_MOST_SAID = 160


def why(cmd: str | Sequence[str], outcome: process.Outcome) -> str:
    """What a failed run says about itself, on one line.

    The tests that failed; without one, its first error; or else its last
    line, which for Jest, Vitest and node --test says nothing of a failure.
    """
    if outcome.problem:
        return outcome.problem
    lines = failing_tests(kind(cmd), outcome.output)
    if lines:
        return named(lines)
    if outcome.signal:
        return outcome.summary
    error = _ERROR_LINE.search(outcome.output)
    stopped = _NODE_FILE.search(outcome.output)
    if error:
        return error[1][:_MOST_SAID]
    return f"{stopped[1]} ended before its tests did" if stopped else outcome.summary


def named(lines: Sequence[str]) -> str:
    """The first failing test on [lines], from ``failing_tests``, and how many more there are."""
    marks = re.compile(r"^(?:(?:not ok|✖) (?:\d+ - )?|\(fail\) |✗ |● |FAIL\s+)")
    tests = list(dict.fromkeys(marks.sub("", without_durations(line)).strip() for line in lines))
    more = f" and {len(tests) - 1} more" if len(tests) > 1 else ""
    return tests[0][:_MOST_SAID] + more


# The error a failing test shows, by its name; or in the TAP that node prints, without one.
_SHOWN_ERROR = re.compile(
    r"^\s*(?:E\s+)?(?:(?:\w+\.)*\w*(?:Error|Exception)(?: \[\w+\])?: (?P<said>.*)"
    r"|error: (?:'(?P<tap>.*)'|(?P<more>[|>]).*))$",
    re.M,
)
_NO_SUCH_NAME = re.compile(
    r"name '(\w+)' is not defined|([\w$]+) is not defined$|has no attribute '(\w+)'"
    r"|cannot import name '(\w+)'|(?:^|\.)([\w$]+) is not a function"
)


def missing_names(runner: str, output: str) -> frozenset[str]:
    """The names that the failing tests in [output] say are not there, when they say nothing else.

    Empty as soon as one of them fails for another reason, such as a wrong value.
    """
    said = [
        match["said"] or match["tap"] or ""
        for match in _SHOWN_ERROR.finditer(output)
        if not re.match(r"\d+ subtests? failed$", match["tap"] or "")
    ]
    names = [_NO_SUCH_NAME.search(text) for text in said]
    tests = 0
    if runner not in (VITEST, NODE):
        # Vitest shows an error once for every test it failed, and node every error; the
        # others show some failures, such as a plain assert, with no error's name.
        tests = len(set(failing_tests(runner, output)))
    if not all(names) or len(names) < tests:
        return frozenset()
    return frozenset(name for match in names if match for name in match.groups() if name)


def missing_expectations(expect: Sequence[str], output: str) -> list[str]:
    """The expected texts that [output] does not show.

    Each text must appear somewhere in the output.  When a failure marker
    (``not ok`` or ``✖``) is listed as well, the other texts must appear on
    a line that carries the marker: Node's test runner prints the name of
    every test it runs, passed or failed, so a name alone shows only that
    the test ran.
    """
    markers = [text for text in expect if text in FAILURE_MARKERS]
    if not markers:
        return [text for text in expect if text not in output]
    failing = [line for line in output.splitlines() if any(mark in line for mark in markers)]
    absent = [mark for mark in markers if mark not in output]
    return absent + [
        text
        for text in expect
        if text not in FAILURE_MARKERS and not any(text in line for line in failing)
    ]


# The checks below read test files instead of running them, so that a spec
# which has drifted from the code is found in seconds.


# How long a test took, as the runners write it: in round brackets by go and node; in square ones,
# after a space, by bun (``[0.90ms]``) and by dotnet, in up to two units (``[1 m 2 s]``); in words
# by XCTest, and by Swift Testing, which counts the test's issues after it.  A parameter in the
# name of a pytest test, such as ``test_ttl[30 s]``, has no space before it.
_TIMED_EXPECT = re.compile(
    r"\(\d+(?:\.\d+)?m?s\)"
    r"|(?<!\S)\[(?:\d+\.\d\dms|(?:<\s*)?\d+(?:\.\d+)? (?:h|m?s|m)(?: \d+ [ms])?)\]"
    r"|\(\d+(?:\.\d+)? seconds\)\."
    r"|after \d+(?:\.\d+)? seconds(?: with \d+ issues?(?: \(including [^()]*\))?)?\."
)


def without_durations(text: str) -> str:
    """[text] with the test durations a runner prints taken out."""
    return _TIMED_EXPECT.sub("", text)


def timed_expects(mutation: Mutation) -> list[str]:
    """Expect texts that pin a runner's elapsed time instead of just its failure."""
    return [
        f'"expect" text {text!r} contains a test duration; leave the duration out '
        "so it matches runs of different lengths"
        for text in mutation.expect
        if _TIMED_EXPECT.search(text)
    ]


def weak_expects(mutation: Mutation) -> list[str]:
    """Why a flutter or dart test mutation cannot tell its test failing from its test running.

    flutter test prints each test's name as the test starts, and so does dart
    test with its expanded reporter.  Only a name followed by `` [E]`` is
    printed when that test fails and at no other time, by the compact,
    expanded and failures-only reporters.  (The github reporter, their default
    on GitHub's runners, prints no `` [E]`` at all, so a spec names a reporter.)
    """
    if kind(mutation.cmd) not in (FLUTTER, DART):
        return []
    if any(text.endswith(" [E]") for text in mutation.expect):
        return []
    if not mutation.expect:
        return ['"expect" is empty, so any failure at all would count as caught']
    return [
        'no "expect" text ends with " [E]", and a test\'s name alone can be printed '
        "when the test merely starts"
    ]


def dart_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """The ``<name> [E]`` texts a flutter or dart test mutation expects, naming no test it runs."""
    expected = [text[: -len(" [E]")] for text in mutation.expect if text.endswith(" [E]")]
    if not expected or kind(mutation.cmd) not in (FLUTTER, DART):
        return []
    found = words(mutation.cmd)
    cwd = _cwd(mutation, root, found)
    after = found[_index(found, "test") + 1 :]
    targets = [cwd / word for word in after if word.endswith(".dart") or (cwd / word).is_dir()]
    files = [target for target in targets if not target.is_dir()]
    folders = [target for target in targets if target.is_dir()]
    if not targets:
        folders = [cwd / "test"]
    for folder in folders:
        files.extend(sorted(folder.rglob("*_test.dart")))
    declared: set[str] = set()
    for path in files:
        if not path.is_file():
            return [f"no test file {_shown(path, root)}"]
        names = _dart_test_names(path)
        if names is None:
            return []
        declared |= names
    # The runner prints a test's groups before its own name, so a name that
    # still exists ends with a declared one, or is the end of one.  flutter
    # also prints the variant a test ran for, which is in no test file; a name
    # that is declared as it stands is left whole.
    return [
        f'no test is named "{name}"'
        for name in expected
        if not any(
            title.endswith(known) or known.endswith(title)
            for title in (name, VARIANT.sub("", name))
            for known in declared
            if known
        )
    ]


# The flags of go test that take the word after them as their value.  A pattern such as .*, or
# a file such as ./cover.out, starts with a dot just as a package does.
_GO_TAKES_A_VALUE = re.compile(
    r"--?(?:run|skip|bench|fuzz|list|(?:bench|fuzz|fuzzminimize)time|timeout|count|cpu|parallel"
    r"|shuffle|vet|exec|o|outputdir|trace|cover(?:mode|pkg|profile)"
    r"|(?:block|cpu|mem|mutex)profile(?:rate|fraction)?"
    r"|p|tags|mod|modfile|overlay|pgo|pkgdir|toolexec|buildmode|compiler|installsuffix"
    r"|(?:asm|gc|gccgo|ld)flags)"
)


def go_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """What a ``go test`` mutation names that no test in its packages is called.

    A ``-run`` pattern that matches no test runs nothing, and ``go test``
    then answers "ok", so the mutation would read MISSED however its code is
    broken.  An expected ``--- FAIL: <name>`` that no test prints can never
    be met.
    """
    if kind(mutation.cmd) != GO:
        return []
    found = words(mutation.cmd)
    cwd = _cwd(mutation, root, found)
    go, test = _index(found, "go"), _index(found, "test")
    for flag in (go + 1, test + 1):
        if found[flag : flag + 1] == ["-C"] and flag + 1 < len(found):
            cwd = cwd / found[flag + 1]
            test = max(test, flag + 1)
    named: list[str] = []
    ended = False
    args = iter(found[test + 1 :])
    for word in args:
        if word in ("-args", "--args"):
            break  # The rest is for the tests themselves.
        if word.startswith("-"):
            ended = bool(named)
            if _GO_TAKES_A_VALUE.fullmatch(word):
                next(args, None)
        elif ended:
            break  # So is a word after the packages, which stand together.
        else:
            named.append(word)
    packages = [word for word in named if word.startswith(".")]
    folders: list[pathlib.Path] = []
    for package in packages or ["./..."]:
        if package.endswith("..."):
            base = cwd / package[: -len("...")]
            folders.extend(path for path in [base, *base.rglob("*")] if path.is_dir())
        else:
            folders.append(cwd / package)
    missing = [_shown(folder, root) for folder in folders if not folder.is_dir()]
    if missing:
        return [f"no package {', '.join(missing)}"]
    declared = {
        name
        for folder in folders
        for path in folder.glob("*_test.go")
        for name in _go_test_names(path)
    }
    run = next((word.split("=", 1)[1] for word in found if word.startswith("-run=")), None)
    if run is None and "-run" in found and found.index("-run") + 1 < len(found):
        run = found[found.index("-run") + 1]
    problems = []
    # Go matches the first part of a pattern against the top-level tests' names.
    if run is not None and not any(re.search(run.split("/")[0], name) for name in declared):
        problems.append(f"-run {run} matches no test, so nothing would run")
    for text in mutation.expect:
        if text.startswith("--- FAIL: "):
            name = text[len("--- FAIL: ") :].split()[0].split("/")[0]
            if name not in declared:
                problems.append(f'no test is named "{name}"')
    return problems


_JUNIT_CLASS = re.compile(r"\bclass\s+(\w+)\b([^{]*)\{")
_JUNIT_TEST = r"@(?:\w+\.)*Test\b"
_JUNIT_METHOD = re.compile(
    _JUNIT_TEST + r"\s*(?:\([^()]*\)\s*)?(?:\w+\s+)*(?:void|fun)\s+(\w+|`[^`\n]+`)\s*\("
)
_JUNIT_NON_CODE = re.compile(
    r'''//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])'|""".*?"""|"(?:\\.|[^"\\])*"''', re.S
)


def junit_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Gradle and Maven expectations that no local Java or Kotlin test can meet."""
    runner = kind(mutation.cmd)
    if runner not in (GRADLE, MAVEN) or not mutation.expect:
        return []
    found = words(mutation.cmd)
    selected = [word.removeprefix("-Dtest=") for word in found if word.startswith("-Dtest=")]
    if len(selected) > 1 or (selected and not re.fullmatch(r"\w+(?:\.\w+)*", selected[0])):
        return []  # Surefire also accepts patterns, lists and method selectors.

    expected = []
    for text in mutation.expect:
        if runner == GRADLE:
            owner, _, name = text.partition(" > ")
            if not re.fullmatch(r"\w+(?:\.\w+)*", owner):
                continue
        else:
            owner, name = (selected[0] if selected else ""), text
        name = name.removesuffix("()")
        # A bare Maven expect may also be part of an assertion message.
        if runner == MAVEN and " " in name and not text.endswith("()"):
            continue
        if re.fullmatch(r"[^\W\d]\w*(?: \w+)*", name):
            expected.append((owner.rsplit(".", 1)[-1], name))
    if not expected:
        return []

    declared: dict[str, set[str]] = {}
    uncertain: set[str] = set()
    try:
        cwd = _cwd(mutation, root, found).resolve()
        if not cwd.is_relative_to(root.resolve()):
            return []
        # Android keeps Kotlin tests under src/test/java, so both kinds are read in either folder.
        for pattern in ("src/test/**/*.java", "src/test/**/*.kt"):
            for path in cwd.rglob(pattern):
                if not path.resolve().is_relative_to(cwd):
                    return []
                stat = path.stat()
                classes, names = _junit_names(path, stat.st_mtime_ns, stat.st_size)
                if names is None:
                    uncertain.update(classes)
                else:
                    declared.setdefault(classes[0], set()).update(names)
        # Tests in another language are not read, so a name without its class may be one of theirs.
        others = any(
            next(cwd.rglob(pattern), None)
            for pattern in ("src/test/**/*.groovy", "src/test/**/*.scala")
        )
    except (OSError, UnicodeError, RuntimeError):
        return []
    if not declared:
        return []
    problems = []
    for owner, name in expected:
        if owner in uncertain or (not owner and (uncertain or others)):
            continue
        if owner and owner not in declared:
            # Not in the Java or Kotlin tests read here: it may be an instrumented or Groovy test.
            continue
        known = [declared.get(owner, set())] if owner else declared.values()
        if not any(name in names for names in known):
            where = f" in {owner}" if owner else ""
            problems.append(f'no test is named "{name}"{where}')
    return problems


@functools.cache
def _junit_names(
    path: pathlib.Path, _mtime: int, _size: int
) -> tuple[list[str], frozenset[str] | None]:
    """None means the runner may know a name the source alone cannot tell us."""
    source = _JUNIT_NON_CODE.sub(" ", path.read_text(encoding="utf-8"))
    classes = _JUNIT_CLASS.findall(source)
    owners = [owner for owner, _ in classes]
    if len(classes) != 1 or re.search(r"\b(?:extends|implements)\b|:", classes[0][1]):
        return owners, None
    if re.search(r"@(?:\w+\.)*(?:\w+Test|TestFactory|TestTemplate|DisplayName\w*)\b", source):
        return owners, None
    if re.search(r"\bimport\s+\S+\.Test\s+as\b", source):
        return owners, None
    matches = _JUNIT_METHOD.findall(source)
    if len(matches) != len(re.findall(_JUNIT_TEST, source)):
        return owners, None
    return owners, frozenset(name.strip("`") for name in matches)


_CARGO_FAILED_TEST = re.compile(r"^test (?P<path>\S+) \.\.\. FAILED$")


def cargo_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each failed test a ``cargo test`` mutation expects that no test of the crate is named."""
    if kind(mutation.cmd) != CARGO:
        return []
    expected = [
        match["path"].split("::")
        for text in mutation.expect
        if (
            match := _CARGO_FAILED_TEST.fullmatch(text.strip())
            or _CARGO_TERSE.fullmatch(text.strip())
        )
        and match["path"]
    ]
    if not expected:
        return []

    found = words(mutation.cmd)
    crate = _cwd(mutation, root, found)
    for index, word in enumerate(found):
        if word == "--manifest-path" and index + 1 < len(found):
            manifest = pathlib.Path(found[index + 1])
            crate = manifest.parent if manifest.name == "Cargo.toml" else manifest
            if not manifest.is_absolute():
                crate = _cwd(mutation, root, found) / crate
            break
        if word.startswith("--manifest-path="):
            manifest = pathlib.Path(word.split("=", 1)[1])
            crate = manifest.parent if manifest.name == "Cargo.toml" else manifest
            if not manifest.is_absolute():
                crate = _cwd(mutation, root, found) / crate
            break

    declared = {
        name
        for folder in (crate / "src", crate / "tests")
        if folder.is_dir()
        for path in folder.rglob("*.rs")
        for name in _rust_test_names(path)
    }
    if "" in declared:
        return []  # A macro of the crate's own makes up the names of its tests.
    # A test that runs once for each of its cases prints their names after its own.
    return [f'no test is named "{path[-1]}"' for path in expected if declared.isdisjoint(path[-2:])]


def _rust_test_names(path: pathlib.Path) -> frozenset[str]:
    stat = path.stat()
    return _read_rust_test_names(path, stat.st_mtime_ns, stat.st_size)


@functools.cache
def _read_rust_test_names(path: pathlib.Path, _mtime: int, _size: int) -> frozenset[str]:
    return rust.names(path.read_text(encoding="utf-8", errors="replace"))


def pytest_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each ``FAILED <file>::<test>`` a pytest mutation expects whose file or test is gone."""
    if kind(mutation.cmd) != PYTEST:
        return []
    cwd = root / mutation.cwd
    problems = []
    for text in mutation.expect:
        match = _PYTEST_ID.match(text)
        if not match:
            continue
        relative = match["file"]
        path = next((base / relative for base in (cwd, root) if (base / relative).is_file()), None)
        if path is None:
            problems.append(f"no test file {relative}")
            continue
        for name in filter(None, match["rest"].split("::")):
            found, has_bases = _pytest_definition(path, name)
            if not found:
                problems.append(f'no test or class is named "{name}" in {relative}')
                break
            if has_bases:
                # A class with base classes may inherit the test that follows.
                break
    return problems


_UNITTEST_EXPECT = re.compile(r"^(?:FAIL|ERROR): ([A-Za-z_]\w*)(?=\s|\(|$)")
_UNITTEST_CLASS = re.compile(r"^[ \t]*class[ \t]+(\w+)[ \t]*(?:\(([^)]*)\))?[ \t]*:", re.M)


def unittest_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each ``FAIL: <method>`` a unittest mutation expects that its modules no longer define.

    Only a command that names its test modules is checked.  Discovery, a
    module that cannot be found as a file under the spec's folder, and a
    test class that may inherit the method from a base other than
    ``unittest.TestCase`` are all skipped: a name missing from the files
    read then proves nothing, and the check never reports a test that
    exists.
    """
    if kind(mutation.cmd) != UNITTEST:
        return []
    expected: list[str] = []
    for text in mutation.expect:
        match = _UNITTEST_EXPECT.match(text)
        if match and match[1] not in expected:
            expected.append(match[1])
    if not expected:
        return []
    args = words(mutation.cmd)[3:]
    targets: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "discover":
            return []
        if arg in ("-k", "--durations"):
            index += 2
            continue
        if not arg.startswith("-"):
            targets.append(arg)
        index += 1
    if not targets:
        return []
    cwd = root / mutation.cwd
    resolved: list[tuple[pathlib.Path, str | None]] = []
    for target in targets:
        item = _unittest_target(cwd, target)
        if item is None:
            return []
        resolved.append(item)
    problems = []
    for name in expected:
        if any(_pytest_definition(path, name)[0] for path, _ in resolved):
            continue
        if any(not _unittest_checkable(path, class_name) for path, class_name in resolved):
            continue
        problems.append(f'no test is named "{name}"')
    return problems


def _unittest_target(cwd: pathlib.Path, target: str) -> tuple[pathlib.Path, str | None] | None:
    """The file a unittest target names, and its test class when it names one.

    A target is a module (``tests.test_refunds``), a class or method in one
    (``tests.test_refunds.RefundTest``), or a path
    (``tests/test_refunds.py``).  None when no file under [cwd] answers to
    it, or when it names a package, whose tests may be re-exported from
    modules this check does not read.
    """
    if target.endswith(".py") or "/" in target or "\\" in target:
        path = cwd / target.replace("\\", "/")
        return (path, None) if path.is_file() else None
    parts = target.split(".")
    if not all(part.isidentifier() for part in parts):
        return None
    for end in range(len(parts), 0, -1):
        path = cwd.joinpath(*parts[:end]).with_suffix(".py")
        if path.is_file():
            rest = parts[end:]
            if len(rest) > 2:
                return None
            return path, rest[0] if rest else None
        if cwd.joinpath(*parts[:end], "__init__.py").is_file():
            return None
    return None


def _unittest_checkable(path: pathlib.Path, class_name: str | None) -> bool:
    """Whether a method missing from [path] is really gone, not inherited.

    A class whose only base is ``unittest.TestCase`` (or ``TestCase``
    imported from unittest) inherits no test method, and neither does a
    class with no base.  Any other base may provide the method, so the
    file, or the named class in it, is not checked.  A named class the
    file does not define cannot be resolved either.
    """
    stat = path.stat()
    source = _pytest_source(path, stat.st_mtime_ns, stat.st_size)
    imported = any(
        re.search(r"\bTestCase\b", group)
        for group in re.findall(r"^from unittest import\s+(\([^)]*\)|[^\n]*)", source, re.M)
    )

    def only_test_case(bases: str) -> bool:
        return all(
            base.strip() == "unittest.TestCase" or (base.strip() == "TestCase" and imported)
            for base in bases.split(",")
            if base.strip()
        )

    classes = _UNITTEST_CLASS.findall(source)
    if class_name is not None:
        named = [bases for name, bases in classes if name == class_name]
        return bool(named) and all(only_test_case(bases) for bases in named)
    return all(only_test_case(bases) for _, bases in classes)


def phpunit_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each ``<class>::<method>`` a PHPUnit mutation expects that its test files no longer declare.

    Only a command that names its test files is checked.  A folder, no file
    at all, a ``--filter``, a file that cannot be found, and a test class
    that extends another test class or uses a trait, either of which may
    supply the method, are all skipped: a name missing from the files read
    then proves nothing, and the check never reports a test that exists.
    PHP method names ignore case, so names are compared without it.
    """
    if kind(mutation.cmd) != PHPUNIT:
        return []
    expected: list[str] = []
    for text in mutation.expect:
        match = _PHPUNIT_EXPECT.match(text)
        if match and match["method"] not in expected:
            expected.append(match["method"])
    if not expected:
        return []
    found = words(mutation.cmd)
    args = found[_index(found, "phpunit") + 1 :]
    files: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--filter" or arg.startswith("--filter="):
            return []
        if arg in _PHPUNIT_VALUE_OPTIONS:
            index += 2
            continue
        if not arg.startswith("-"):
            if not arg.endswith(".php"):
                return []
            files.append(arg)
        index += 1
    if not files:
        return []
    cwd = _cwd(mutation, root, found)
    sources = []
    for name in files:
        path = cwd / name
        if not path.is_file():
            return []
        stat = path.stat()
        source = _pytest_source(path, stat.st_mtime_ns, stat.st_size)
        if any(
            base.lstrip("\\") not in _PHPUNIT_TEST_CASE for base in _PHP_EXTENDS.findall(source)
        ):
            return []
        body = _PHP_CLASS_BODY.search(source)
        if body and _PHP_TRAIT_USE.search(source, body.end()):
            return []
        sources.append(source)
    declared = {
        name.casefold()
        for source in sources
        for pattern in (_PHP_TEST_METHOD, _PHP_MARKED_TEST)
        for name in pattern.findall(source)
    }
    return [f'no test is named "{name}"' for name in expected if name.casefold() not in declared]


_PHPUNIT_EXPECT = re.compile(r"\s*(?:\d+\)\s+)?[\w\\]+::(?P<method>\w+)")
_PHPUNIT_VALUE_OPTIONS = frozenset(
    {
        "-c",
        "--configuration",
        "--bootstrap",
        "--testsuite",
        "--exclude-testsuite",
        "--group",
        "--exclude-group",
        "--covers",
        "--uses",
        "--log-junit",
        "--log-teamcity",
        "--cache-directory",
        "--coverage-clover",
        "--coverage-html",
        "--coverage-php",
        "--coverage-text",
        "--coverage-xml",
        "--order-by",
        "--random-order-seed",
    }
)
_PHPUNIT_TEST_CASE = frozenset({"TestCase", "PHPUnit\\Framework\\TestCase"})
_PHP_EXTENDS = re.compile(r"\bclass\s+\w+\s+extends\s+([\w\\]+)")
# A ``use`` inside a class body brings in a trait; the imports above the class are not read.
_PHP_CLASS_BODY = re.compile(r"\bclass\s+\w+[^{]*\{")
_PHP_TRAIT_USE = re.compile(r"^\s*use\s+\\?\w", re.M)
_PHP_TEST_METHOD = re.compile(r"\bfunction\s+(test\w*)\s*\(", re.I)
_PHP_MARKED_TEST = re.compile(
    r"(?:#\[[^\]]*\bTest\b[^\]]*\]|@test\b)[^{;]*?\bfunction\s+(\w+)\s*\(", re.S
)


def dotnet_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each ``Failed <namespace>.<class>.<method>`` a dotnet test mutation expects that the
    project no longer declares as a test.

    The project is the spec's folder, or the folder or ``.csproj`` the command
    names; a solution or anything else it cannot map is skipped.  A test is a
    method marked ``[Fact]``, ``[Theory]``, ``[Test]``, ``[TestCase]`` or
    ``[TestMethod]`` in a class of that name in that namespace, block or
    file-scoped.  A nested class, a class with a base class, and a ``partial``
    class that lacks the method are skipped, since the method may be declared
    where this check cannot see it, so the check never reports a test that exists.
    For the same reason, in a project that gives its tests names of their own
    (``DisplayName``, ``TestName``, ``SetName``), a name that matches no class
    is skipped: it may be one of those.
    """
    if kind(mutation.cmd) != DOTNET:
        return []
    expected: list[str] = []
    for text in mutation.expect:
        match = _DOTNET_EXPECT.match(text)
        if match and match["name"] not in expected:
            expected.append(match["name"])
    if not expected:
        return []
    found = words(mutation.cmd)
    folder = _dotnet_project(_cwd(mutation, root, found), found[_index(found, "test") + 1 :])
    if folder is None:
        return []
    sources = [
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(folder.rglob("*.cs"))
        if not {"bin", "obj"} & set(path.relative_to(folder).parts)
    ]
    classes = [item for source in sources for item in _dotnet_classes(source)]
    named = any(_CS_OWN_NAME.search(source) for source in sources)
    problems = []
    for name in expected:
        if "+" in name or name.count(".") < 1:
            continue
        *namespace, cls, method = name.split(".")
        matches = [c for c in classes if c.name == cls and c.namespace == ".".join(namespace)]
        if not matches and named:
            continue
        if any(c.nested or c.inherits for c in matches):
            continue
        if any(method in c.tests for c in matches):
            continue
        if any(c.partial for c in matches):
            continue
        problems.append(f'no test is named "{name}"')
    return problems


@dataclasses.dataclass(frozen=True)
class _DotnetClass:
    name: str
    namespace: str
    nested: bool
    inherits: bool
    partial: bool
    tests: frozenset[str]


def _dotnet_project(cwd: pathlib.Path, args: list[str]) -> pathlib.Path | None:
    """The folder of the project a ``dotnet test`` command tests, or None for a solution."""
    target = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in _DOTNET_VALUE_OPTIONS:
            index += 2
            continue
        if not arg.startswith("-"):
            if target is not None:
                return None
            target = arg
        index += 1
    if target is None:
        return cwd if cwd.is_dir() and not any(cwd.glob("*.sln*")) else None
    path = cwd / target
    if path.suffix == ".csproj" and path.is_file():
        return path.parent
    if path.is_dir() and not any(path.glob("*.sln*")):
        return path
    return None


def _dotnet_classes(source: str) -> list[_DotnetClass]:
    """The classes in one C# file, with their namespace and the test methods in their body."""
    file_scoped = _CS_FILE_NAMESPACE.search(source)
    blocks = [
        (match.end() - 1, _closing_brace(source, match.end() - 1), match["name"])
        for match in _CS_BLOCK_NAMESPACE.finditer(source)
    ]
    spans = [
        (match.end() - 1, _closing_brace(source, match.end() - 1))
        for match in _CS_CLASS.finditer(source)
    ]
    result = []
    for match, (start, end) in zip(_CS_CLASS.finditer(source), spans, strict=True):
        enclosing = [name for open_, close, name in blocks if open_ < start < close]
        namespace = (
            ".".join(enclosing) if enclosing else (file_scoped["name"] if file_scoped else "")
        )
        depth = _brace_depth(source, match.start()) - len(enclosing)
        bases = [base.strip() for base in (match["bases"] or "").split(",") if base.strip()]
        body = list(source[start + 1 : end])
        for inner_start, inner_end in spans:
            if start < inner_start < end:
                inner_class = source.rfind("class", start, inner_start)
                for index in range(max(inner_class, start + 1), min(inner_end + 1, end)):
                    body[index - start - 1] = " "
        body = "".join(body)
        tests = frozenset(
            declaration["method"]
            for declaration in _CS_METHOD.finditer(body)
            if _CS_TEST_ATTRIBUTE.search(declaration["attributes"])
        )
        result.append(
            _DotnetClass(
                name=match["name"],
                namespace=namespace,
                nested=depth > 0,
                inherits=any(not _CS_INTERFACE.match(base) for base in bases),
                partial="partial" in match["modifiers"].split(),
                tests=tests,
            )
        )
    return result


def _closing_brace(source: str, start: int) -> int:
    """The index of the brace that closes the one at [start], or the end of [source]."""
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(source)


def _brace_depth(source: str, end: int) -> int:
    """How many braces are open at [end] in [source]."""
    return source.count("{", 0, end) - source.count("}", 0, end)


_DOTNET_EXPECT = re.compile(r"\s*Failed\s+(?P<name>[\w.+]+)")
_DOTNET_VALUE_OPTIONS = frozenset(
    {
        "-c",
        "--configuration",
        "-f",
        "--framework",
        "--filter",
        "-l",
        "--logger",
        "-o",
        "--output",
        "-r",
        "--runtime",
        "--results-directory",
        "-s",
        "--settings",
        "-a",
        "--test-adapter-path",
        "-v",
        "--verbosity",
        "--collect",
        "-e",
        "--environment",
    }
)
_CS_FILE_NAMESPACE = re.compile(r"^\s*namespace\s+(?P<name>[\w.]+)\s*;", re.M)
_CS_BLOCK_NAMESPACE = re.compile(r"\bnamespace\s+(?P<name>[\w.]+)\s*\{")
_CS_CLASS = re.compile(
    r"(?P<modifiers>(?:\b(?:public|internal|private|protected|static|sealed|abstract|partial)\s+)*)"
    r"\bclass\s+(?P<name>\w+)\s*(?:<[^>{]*>)?\s*"
    # A primary constructor's parameters, as in ``class RefundTest(Database db)``.
    r"(?:\([^)]*\)\s*)?"
    r"(?::\s*(?P<bases>[^{]+?))?\s*(?:where\b[^{]*)?\{"
)
_CS_INTERFACE = re.compile(r"I[A-Z]\w*(?:<.*>)?$")
_CS_METHOD = re.compile(
    # An attribute may hold brackets or strings of its own: ``[InlineData(new[] { 1 })]``.
    r'(?P<attributes>(?:\[(?:[^\[\]"]|"(?:\\.|[^"\\])*"|\[[^\[\]]*\])*\]\s*)*)'
    r"(?:\b(?:public|private|protected|internal|static|async|virtual|override|sealed)\s+)*"
    r"[\w<>\[\],.?]+\s+(?P<method>\w+)\s*(?:<[^>(]*>)?\s*\("
)
_CS_TEST_ATTRIBUTE = re.compile(r"\b(?:Fact|Theory|Test|TestCase|TestMethod)\b")
# A name a project gives a test, which ``dotnet test`` prints in place of the method's.
_CS_OWN_NAME = re.compile(
    r"\b(?:DisplayName|TestName)\s*=|\.SetName\s*\(|\[\s*(?:Data)?TestMethod\s*\(\s*\""
)


def js_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """The Jest or Vitest failure names that explicit test files no longer declare."""
    runner = kind(mutation.cmd)
    if runner not in (JEST, VITEST):
        return []
    expected = [
        line.lstrip()
        for line in mutation.expect
        if "\n" not in line and line.strip() != "● Console" and _FAILURE_LINE[runner](line)
    ]
    if not expected:
        return []
    cwd, targets = _js_targets(mutation, root, runner)
    if not targets:
        return []
    names = {path: _js_test_names(path) for path in targets}
    if runner == JEST:
        if any(value is None for value in names.values()):
            return []
        headings = [
            "● " + " \u203a ".join(parts) for values in names.values() for parts in values or ()
        ]
        return [
            f'no test is named "{line[2:]}"'
            for line in expected
            if not any(heading.startswith(line) for heading in headings)
        ]
    problems = []
    for line in expected:
        file, _, title = line[5:].lstrip().partition(" > ")
        if not title:
            continue
        for base in (cwd, root):
            key = _local_js_path(base / file.replace("\\", "/"), root)
            if key is None or key not in names:
                continue
            titles = names[key]
            if titles is not None and not any(
                " > ".join(parts).startswith(title) for parts in titles
            ):
                problems.append(f'no test is named "{title}" in {_shown(key, root.resolve())}')
            break
    return problems


def node_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Expected Node test titles no longer declared by explicitly named files."""
    if kind(mutation.cmd) != NODE or not any(
        text.strip() in FAILURE_MARKERS for text in mutation.expect
    ):
        return []
    expected = [
        text.strip()
        for text in mutation.expect
        if text.strip() and text.strip() not in FAILURE_MARKERS and "\n" not in text
    ]
    if not expected:
        return []
    _, targets = _js_targets(mutation, root, NODE)
    if not targets:
        return []
    groups = [_js_test_names(path, node=True) for path in targets]
    if any(group is None for group in groups):
        return []
    # TAP reports suites and their children on separate lines. Expectations
    # are substrings of the output, not necessarily complete names.
    titles = {title for group in groups for parts in group or () for title in parts}
    return [
        f'no test is named "{title}"' for title in expected if not any(title in t for t in titles)
    ]


_JS_FILE = re.compile(r"\.(?:[cm]?[jt]s|[jt]sx)$", re.I)
_JS_SWITCHES = frozenset(
    {
        "--runInBand",
        "-i",
        "--runTestsByPath",
        "--ci",
        "--silent",
        "--no-color",
        "--run",
        "--watch=false",
    }
)
_JS_OPTIONS = frozenset({"--reporter", "--reporters", "--testNamePattern", "-t", "--config", "-c"})
_NODE_OPTIONS = frozenset(
    {
        "--test-reporter",
        "--test-reporter-destination",
        "--test-name-pattern",
        "--test-skip-pattern",
        "--test-concurrency",
        "--test-timeout",
    }
)


def _js_targets(
    mutation: Mutation, root: pathlib.Path, runner: str
) -> tuple[pathlib.Path, list[pathlib.Path]]:
    """Take only explicit source paths of a directly invoked runner, never a broad filter."""
    found = words(mutation.cmd)
    cwd = root / mutation.cwd
    if isinstance(mutation.cmd, str) and found[:1] == ["cd"] and found[2:3] == ["&&"]:
        cwd /= found[1]
        found = found[3:]
    if found and _program(found[0]) in _LAUNCHERS:
        found = found[1:]
        if found[:1] in (["--no-install"], ["--"]):
            found = found[1:]
    if runner == NODE:
        if not found or _program(found[0]) != "node" or found[1:2] != ["--test"]:
            return cwd, []
        args = iter(found[2:])
    else:
        if not found or _program(found[0]) != runner:
            return cwd, []
        args = iter(found[1:])
    files = []
    for word in args:
        if word == "--" or (
            runner != NODE and (word in _JS_SWITCHES or (word == "run" and runner == VITEST))
        ):
            continue
        option, equals, value = word.partition("=")
        if option in (_NODE_OPTIONS if runner == NODE else _JS_OPTIONS):
            if not (value if equals else next(args, "")):
                return cwd, []
            continue
        if word.startswith("-") or not _JS_FILE.search(word) or any(c in word for c in "*?[]$"):
            return cwd, []
        path = _local_js_path(cwd / word.replace("\\", "/"), root)
        if path is None:
            return cwd, []
        files.append(path)
    return cwd, list(dict.fromkeys(files))


def _local_js_path(path: pathlib.Path, root: pathlib.Path) -> pathlib.Path | None:
    try:
        path = path.resolve()
        return path if path.is_relative_to(root.resolve()) else None
    except (OSError, RuntimeError, ValueError):
        return None


# Read just the tokens that distinguish test declarations from comments and
# quoted data, and keep parentheses to recover nested describe calls.
_JS_TOKEN = re.compile(
    r"""//[^\r\n]*|/\*.*?\*/|'(?:[^'\\\r\n]|\\.)*'|"(?:[^"\\\r\n]|\\.)*"|"""
    r"""`(?:[^`\\]|\\.)*`|[\w$]+|[^\s]""",
    re.S,
)
_JS_CALLS = frozenset({"describe", "test", "it", "fit", "xit", "fdescribe", "xdescribe", "xtest"})
_JS_MODIFIERS = frozenset({"only", "skip", "todo", "concurrent", "sequential", "fails"})
_JS_TEST_MODULES = frozenset({JEST, VITEST, "@jest/globals"})


def _js_test_names(path: pathlib.Path, *, node: bool = False) -> frozenset[tuple[str, ...]] | None:
    """None if a runtime or unsupported name could have generated the expected title."""
    try:
        stat = path.stat()
        if path.is_file():
            return _read_js_test_names(path, stat.st_mtime_ns, stat.st_size, node)
    except (OSError, UnicodeError):
        pass
    return None


@functools.cache
def _read_js_test_names(
    path: pathlib.Path, _mtime: int, _size: int, node: bool
) -> frozenset[tuple[str, ...]] | None:
    source = path.read_text(encoding="utf-8-sig")
    tokens = [word for word in _JS_TOKEN.findall(source) if not word.startswith(("/*", "//"))]
    if any(
        word in ("/", "'", '"', "`") or (word.startswith("`") and "${" in word) for word in tokens
    ):
        # Slash can start a regexp; interpolation can contain anything. Don't
        # mistake those for calls or take punctuation in them as syntax.
        return None
    names = set()
    suites: list[tuple[int, str]] = []
    depth = 0
    node_module = ("'node:test'", '"node:test"')
    modules = _JS_TEST_MODULES | {"node:test"} if node else _JS_TEST_MODULES
    for i, word in enumerate(tokens):
        if node:
            if word == "test" and tokens[max(0, i - 1) : i] == ["."]:
                # Context subtests may have runtime titles.
                return None
            if word in node_module and tokens[max(0, i - 1) : i] == ["from"]:
                last_import = next((j for j in range(i - 2, -1, -1) if tokens[j] == "import"), i)
                if tokens[last_import + 1 : last_import + 2] not in (["{"], ["*"], ["test"]):
                    return None
            if (
                word == "test"
                and tokens[i + 1 : i + 4] == ["=", "require", "("]
                and any(part in node_module for part in tokens[i + 4 : i + 5])
            ):
                continue
        if (
            word == "*"
            and tokens[i + 1 : i + 2] == ["as"]
            and tokens[i + 3 : i + 4] == ["from"]
            and any(name.strip("'\"") in modules for name in tokens[i + 4 : i + 5])
        ) or (
            word in ("require", "import")
            and tokens[i + 1 : i + 2] == ["("]
            and any(name.strip("'\"") in modules for name in tokens[i + 2 : i + 3])
            and tokens[max(0, i - 2) : i] != ["}", "="]
            and not (
                node
                and tokens[max(0, i - 2) : i] == ["test", "="]
                and any(part in node_module for part in tokens[i + 2 : i + 3])
            )
        ):
            # Namespaced or aliased tests could carry a title we can't see.
            return None
        if word == "(":
            depth += 1
        elif word == ")":
            depth -= 1
            if depth < 0:
                return None
            while suites and suites[-1][0] > depth:
                suites.pop()
        elif word in _JS_CALLS and (i == 0 or tokens[i - 1] != "."):
            j = i + 1
            while tokens[j : j + 1] == ["."] and tokens[j + 1 : j + 2]:
                if tokens[j + 1] not in _JS_MODIFIERS:
                    return None
                j += 2
            if tokens[j : j + 1] in (["as"], ["="], [":"], ["<"]):
                return None
            if tokens[j : j + 1] != ["("]:
                if i > 0 and tokens[i - 1] == "=":
                    return None
                continue
            if i > 0 and tokens[i - 1] == "function":
                return None
            title, end = [*tokens[j + 1 : j + 3], "", ""][:2]
            if not title.startswith(("'", '"')) or end not in (",", ")"):
                return None
            title = title[1:-1]
            if any(ch not in ("'", '"', "\\") for ch in re.findall(r"\\(.)", title, re.S)):
                return None
            title = re.sub(r"\\(.)", r"\1", title)
            if word.endswith("describe"):
                if tokens[j + 3 : j + 4] not in (["("], ["function"], ["async"]):
                    return None
                if node:
                    names.add((*[name for _, name in suites], title))
                suites.append((depth + 1, title))
            else:
                names.add((*[name for _, name in suites], title))
    return frozenset(names) if depth == 0 else None


_GO_TEST = re.compile(r"^func (Test\w*)\(", re.M)

_PYTEST_ID = re.compile(
    r"^(?:FAILED|ERROR|SUBFAIL(?:ED)?\b.*?) "
    r"(?P<file>(?:[A-Za-z]:)?[^:]*?\.py)(?=::|\s|$)(?P<rest>(?:::[^\s\[]+)*)"
)
_PYTEST_DEFINITION = (
    r"^[ \t]*(?:(?:async[ \t]+)?def[ \t]+{name}\b"
    # A generic class names its type parameters before its bases: ``class TestCart[T](Shared)``.
    r"|class[ \t]+{name}\b[ \t]*(?:\[.*?\][ \t]*(?=[(:]))?(?P<bases>\([^)]*\w[^)]*\))?"
    r"|{name}[ \t]*=)"
)

# What flutter prints after the name of a test that runs once for each value of
# its variant, such as a platform or a Size(800.0, 600.0).
VARIANT = re.compile(r" \(variant: .*\)$")

# A Dart string literal, and the name a test file gives a test: the first
# argument of test(, testWidgets(, blocTest<...>( or testGoldens(, with
# adjacent literals joined.
_DART_LITERAL = r"""(?:r?'(?:[^'\\\n]|\\.)*'|r?"(?:[^"\\\n]|\\.)*")"""
_DART_TITLE = re.compile(rf"\s*{_DART_LITERAL}(?:\s*{_DART_LITERAL})*")
_DART_TEST = re.compile(
    r"(?<![\w$.])(?:test|testWidgets|blocTest|testGoldens)\s*(?:<[^()]*?>)?\s*\(\s*"
    rf"({_DART_LITERAL}(?:\s*{_DART_LITERAL})*)?"
)


def _go_test_names(path: pathlib.Path) -> frozenset[str]:
    """The top-level tests a Go test file declares, each version of the file read once."""
    stat = path.stat()
    return _read_go_test_names(path, stat.st_mtime_ns, stat.st_size)


@functools.cache
def _read_go_test_names(path: pathlib.Path, _mtime: int, _size: int) -> frozenset[str]:
    return frozenset(_GO_TEST.findall(path.read_text(encoding="utf-8", errors="replace")))


def _pytest_definition(path: pathlib.Path, name: str) -> tuple[bool, bool]:
    """Whether a pytest file defines [name], and whether it is a class with base classes.

    Many mutations expect tests from the same few files, so each version of a
    file is read once and each name looked up in it once.
    """
    stat = path.stat()
    return _find_pytest_definition(path, stat.st_mtime_ns, stat.st_size, name)


@functools.cache
def _find_pytest_definition(
    path: pathlib.Path, mtime: int, size: int, name: str
) -> tuple[bool, bool]:
    match = re.search(
        _PYTEST_DEFINITION.format(name=re.escape(name)), _pytest_source(path, mtime, size), re.M
    )
    return match is not None, bool(match and match["bases"])


@functools.cache
def _pytest_source(path: pathlib.Path, _mtime: int, _size: int) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _dart_test_names(path: pathlib.Path) -> frozenset[str] | None:
    """The names a Dart test library gives its tests, its ``part`` files included.

    None when a name is built at run time, as in ``test(c['name'], ...)`` or
    ``'$x'``: a name missing from the others then proves nothing.  Each version
    of a file is read once, because many mutations share a few test files.
    """
    stat = path.stat()
    return _read_dart_test_names(path, stat.st_mtime_ns, stat.st_size)


@functools.cache
def _read_dart_test_names(path: pathlib.Path, _mtime: int, _size: int) -> frozenset[str] | None:
    source = path.read_text(encoding="utf-8", errors="replace")
    for part in re.findall(r"^part\s+'([^']+)';", source, re.M):
        part_path = path.parent / part
        if part_path.is_file():
            source += "\n" + part_path.read_text(encoding="utf-8", errors="replace")
    names: set[str] = set()
    for match in _DART_TEST.finditer(source):
        name = dart_title(match.group(1) or "")
        if name is None:
            return None
        names.add(name)
    return frozenset(names)


# What a backslash stands for in a Dart string: a character by its code, a control character, or
# the very character after it.
_DART_ESCAPE = re.compile(
    r"\\(?:u\{0*([0-9A-Fa-f]{1,5}|10[0-9A-Fa-f]{4})\}|u([0-9A-Fa-f]{4})|x([0-9A-Fa-f]{2})|(.))",
    re.S,
)
_DART_CONTROL = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v"}


def _dart_character(escape: re.Match[str]) -> str:
    code = escape[1] or escape[2] or escape[3]
    return chr(int(code, 16)) if code else _DART_CONTROL.get(escape[4], escape[4])


def dart_title(source: str) -> str | None:
    """The text of the Dart string literals [source] starts with, one after another.

    None when there are none, or when one takes in a value.
    """
    found = _DART_TITLE.match(source)
    if not found:
        return None
    name = ""
    for piece in re.findall(_DART_LITERAL, found[0]):
        if piece.startswith("r"):
            name += piece[2:-1]
            continue
        body = piece[1:-1]
        if re.search(r"(?<!\\)\$", body):
            return None
        name += _DART_ESCAPE.sub(_dart_character, body)
    # Dart writes a character beyond U+FFFF as two halves too.
    return name.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _program(word: str) -> str:
    """The program a command word names: its file name, lower case, without .exe, .bat or .cmd."""
    name = os.path.basename(word.replace("\\", "/")).lower()
    for suffix in (".exe", ".bat", ".cmd"):
        name = name.removesuffix(suffix)
    return name


def _index(found: list[str], program: str) -> int:
    """Where [program] is among the words, or -1 when it is not there."""
    return next((i for i, word in enumerate(found) if _program(word) == program), -1)


def _cwd(mutation: Mutation, root: pathlib.Path, found: list[str]) -> pathlib.Path:
    """The folder a command's test paths are relative to, following a leading ``cd``."""
    cwd = root / mutation.cwd
    if "cd" in found and found.index("cd") + 1 < len(found):
        cwd = cwd / found[found.index("cd") + 1]
    return cwd


def _shown(path: pathlib.Path, root: pathlib.Path) -> str:
    """[path] relative to [root] when it is below it, for messages."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


_RSPEC_HELPER = re.compile(r"(?:let!?\(:\w+\)|subject(?:\(:\w+\))?)\s*\{([^{}]+)\}")
_RSPEC_HOOK = re.compile(
    r"(?:before|after|around)(?:\(:(?:each|all|example|context)\))?\s+do(?:\s+\|\w+\|)?"
)


def _rspec_setup_expression(text: str) -> bool:
    """Only accept simple, self-contained lines that cannot change the block nesting."""
    code = re.sub(r"""(?:'[^'\\]*'|"[^"\\#]*")""", "value", text.strip())
    if not re.fullmatch(r"[\w.:!?@, =()]+", code) or code.endswith((".", ",", "=")):
        return False
    if re.search(r"\b(?:do|end|if|unless|while|until|for|begin|case|class|module|def)\b", code):
        return False
    if re.search(r"\b(?:it|example|specify|describe|context)\b(?!\.)", code):
        return False
    depth = 0
    for char in code:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _rspec_examples(path: pathlib.Path) -> dict[str, list[int]] | None:
    """Index simple quoted blocks. An uncertain nesting invalidates the whole file."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    stack: list[str | None] = []
    in_hook = False
    examples: dict[str, list[int]] = {}
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if re.fullmatch(r"end(?:\s*#.*)?", line):
            if in_hook:
                in_hook = False
                continue
            if not stack:
                return None
            stack.pop()
            continue
        if in_hook:
            if not _rspec_setup_expression(line):
                return None
            continue
        if stack and None not in stack:
            helper = _RSPEC_HELPER.fullmatch(line)
            if helper and _rspec_setup_expression(helper[1]):
                continue
            if _RSPEC_HOOK.fullmatch(line):
                in_hook = True
                continue
        block = re.fullmatch(
            r"""(?:RSpec\.)?(describe|context|it|specify|example)\s+(["'])(.+?)\2\s+do""",
            line,
        )
        if block:
            kind_, quote, name = block.groups()
            if "#{" in name or "\\" in name or quote in name:
                return None
            if kind_ in ("describe", "context"):
                stack.append(name)
            else:
                full = " ".join([s for s in stack if s is not None] + [name])
                examples.setdefault(full, []).append(number)
                stack.append(None)
        elif None not in stack and not line.startswith(("require ", "require_relative ")):
            return None
    return None if stack else examples


def rspec_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Check the file, line and full example name printed by RSpec."""
    if kind(mutation.cmd) != RSPEC:
        return []
    cwd = _cwd(mutation, root, words(mutation.cmd))
    problems = []
    for text in mutation.expect:
        match = re.fullmatch(r"rspec \./(.+\.rb):([0-9]+) # (.+)", text)
        if not match:
            continue
        filename, line, description = match.groups()
        path = (cwd / filename).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            continue
        examples = _rspec_examples(path)
        if examples is None:
            continue
        locations = examples.get(description, [])
        if not locations:
            problems.append(f'no example is named "{description}" in {filename}')
        elif int(line) not in locations:
            problems.append(f'"{description}" now starts on line {locations[0]} of {filename}')
    return problems


_SWIFT_XCTEST_EXPECT = re.compile(
    r"^Test Case '(?:(?P<module>\w+)\.)?(?P<cls>\w+)\.(?P<method>\w+)' failed$"
)
_SWIFT_NON_CODE = re.compile(r'''//[^\n]*|/\*.*?\*/|""".*?"""|"(?:\\.|[^"\\])*"''', re.S)
_SWIFT_TYPE_HEADER = re.compile(
    r"\b(?P<kind>class|extension)\s+(?P<name>\w+)(?:\s*<[^>]*>)?"
    r"(?P<bases>\s*:[^{]*)?(?:\s+where\b[^{]*)?\s*\{"
)
_SWIFT_FUNC = re.compile(r"\bfunc\s+(?P<name>\w+)\s*\(")


def swift_stale_names(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Each failed XCTest case a swift test mutation expects that no Swift test declares.

    The Swift files in the package's ``Tests`` folder are read, in the package
    that ``--package-path`` names when it is given.  A class whose superclass
    is not ``XCTestCase`` is skipped, since it may inherit the test, and so is
    an expect from Swift Testing: the check never reports a test that exists.
    """
    if kind(mutation.cmd) != SWIFT or not mutation.expect:
        return []
    expected = [
        (match["cls"], match["method"])
        for text in mutation.expect
        if (match := _SWIFT_XCTEST_EXPECT.fullmatch(text.strip()))
    ]
    if not expected:
        return []

    found = words(mutation.cmd)
    declared_classes: set[str] = set()
    methods: dict[str, set[str]] = {}
    uncertain: set[str] = set()
    saw_swift = False
    try:
        cwd = (_cwd(mutation, root, found) / _swift_package(found)).resolve()
        if not cwd.is_relative_to(root.resolve()):
            return []
        tests_dir = cwd / "Tests"
        if not tests_dir.is_dir():
            return []
        for path in tests_dir.rglob("*.swift"):
            if not path.resolve().is_relative_to(cwd):
                return []
            saw_swift = True
            stat = path.stat()
            file_classes, file_methods, file_uncertain = _swift_names(
                path, stat.st_mtime_ns, stat.st_size
            )
            declared_classes.update(file_classes)
            uncertain.update(file_uncertain)
            for cls, names in file_methods:
                methods.setdefault(cls, set()).update(names)
    except (OSError, UnicodeError, RuntimeError):
        return []
    if not saw_swift:
        return []

    problems = []
    for cls, method in expected:
        if cls in uncertain:
            continue
        if cls not in declared_classes or method not in methods.get(cls, ()):
            problems.append(f'no test is named "{cls}.{method}"')
    return problems


def _swift_package(found: list[str]) -> str:
    """The folder ``--package-path`` names, or the command's own folder."""
    for index, word in enumerate(found):
        if word == "--package-path" and index + 1 < len(found):
            return found[index + 1]
        if word.startswith("--package-path="):
            return word.partition("=")[2]
    return "."


@functools.cache
def _swift_names(
    path: pathlib.Path, _mtime: int, _size: int
) -> tuple[frozenset[str], tuple[tuple[str, frozenset[str]], ...], frozenset[str]]:
    """The classes one Swift file declares, the functions in each class or extension, and
    the classes whose superclass is not ``XCTestCase``.

    Each version of a file is read once, because many mutations share a few test files.
    """
    source = _SWIFT_NON_CODE.sub(" ", path.read_text(encoding="utf-8"))
    classes: set[str] = set()
    methods: dict[str, set[str]] = {}
    uncertain: set[str] = set()

    pos = 0
    while (match := _SWIFT_TYPE_HEADER.search(source, pos)) is not None:
        decl_kind = match["kind"]
        name = match["name"]
        bases_raw = (match["bases"] or "").lstrip(":").strip()
        if decl_kind == "class":
            classes.add(name)
            if bases_raw:
                first_base = bases_raw.split(",", 1)[0].strip().rsplit(".", 1)[-1]
                if first_base and first_base != "XCTestCase":
                    uncertain.add(name)

        body_start = match.end()
        depth = 1
        i = body_start
        while i < len(source) and depth > 0:
            ch = source[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        body = source[body_start : i - 1 if depth == 0 else i]
        found_funcs = _SWIFT_FUNC.findall(body)
        if found_funcs:
            methods.setdefault(name, set()).update(found_funcs)
        pos = i

    return (
        frozenset(classes),
        tuple((cls, frozenset(names)) for cls, names in sorted(methods.items())),
        frozenset(uncertain),
    )
