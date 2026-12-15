"""What the module knows about each test runner's output."""

from __future__ import annotations

import os
import time

import pytest

from seeitfail import runners


@pytest.mark.parametrize(
    ("cmd", "expected"),
    [
        ("flutter test --no-pub test/x_test.dart", runners.FLUTTER),
        (["fvm", "flutter", "test"], runners.FLUTTER),
        ("dart test test/x_test.dart", runners.DART),
        ("pytest -q tests/test_x.py", runners.PYTEST),
        (["python", "-m", "pytest", "tests"], runners.PYTEST),
        ([r"C:\venv\Scripts\pytest.exe", "tests"], runners.PYTEST),
        ("go test -run ^TestX$ ./pkg/", runners.GO),
        ("node --test test/x.test.mjs", runners.NODE),
        (r".\gradlew.bat testDebugUnitTest", runners.GRADLE),
        ("./gradlew test", runners.GRADLE),
        ("jest tests/refunds.test.js", runners.JEST),
        (["npx", "jest"], runners.JEST),
        ('sh -c "cd app && flutter test"', runners.FLUTTER),
        ("npm test", ""),
        ("node script.js", ""),
    ],
)
def test_the_runner_a_command_runs(cmd, expected):
    assert runners.kind(cmd) == expected


def test_words_keep_windows_backslashes_and_open_a_shell_script():
    assert runners.words(r".\gradlew.bat test") == [r".\gradlew.bat", "test"]
    assert runners.words('sh -c "cd app && go test ./..."') == [
        "cd",
        "app",
        "&&",
        "go",
        "test",
        "./...",
    ]
    assert runners.words(["a b", "c"]) == ["a b", "c"]


def test_the_lines_that_report_a_failing_test():
    output = "\n".join(
        [
            "00:01 +3 -1: a group a test [E]",
            "FAILED tests/test_x.py::test_y - assert 1 == 2",
            "--- FAIL: TestNow (0.00s)",
            "not ok 2 - the limit",
            "ok 1 - fine",
        ]
    )
    assert runners.failing_tests(runners.PYTEST, output) == [
        "FAILED tests/test_x.py::test_y - assert 1 == 2"
    ]
    assert runners.failing_tests(runners.GO, output) == ["--- FAIL: TestNow (0.00s)"]
    assert len(runners.failing_tests("", output)) == 4


def test_junit_reports_are_read_whatever_the_order_of_their_attributes(tmp_path):
    since = time.time() - 1
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "TEST-a.xml").write_text(
        '<testsuites><testsuite name="s">'
        '<testcase classname="C" name="fails"><failure message="no"/></testcase>'
        '<testcase name="errs" classname="C"><error/></testcase>'
        '<testcase name="passes" classname="C"/>'
        "</testsuite></testsuites>"
    )
    (tmp_path / "a" / "TEST-broken.xml").write_text("<testsuite><testcase name=")
    failures = runners.junit_failures("**/*.xml", tmp_path, since)
    assert sorted(failures) == ["errs", "fails"]


def test_junit_reports_written_before_the_run_are_not_read(tmp_path):
    report = tmp_path / "TEST-old.xml"
    report.write_text('<testsuite><testcase name="t"><failure/></testcase></testsuite>')
    an_hour_ago = time.time() - 3600
    os.utime(report, (an_hour_ago, an_hour_ago))
    assert runners.junit_failures("*.xml", tmp_path, time.time() - 60) is None


@pytest.mark.parametrize(
    ("runner", "output", "expected"),
    [
        (runners.GRADLE, "> Task :app:compileDebugKotlin FAILED", True),
        (runners.GRADLE, "Execution failed for task ':app:compileDebugUnitTestKotlin'.", True),
        (
            runners.GRADLE,
            "> Task :app:compileDebugKotlin UP-TO-DATE\n> Task :app:test FAILED",
            False,
        ),
        (runners.GO, "FAIL\texample.com/pkg [build failed]", True),
        (runners.GO, "--- FAIL: TestX (0.00s)", False),
        (runners.PYTEST, "_____ ERROR collecting tests/test_x.py _____", True),
        (runners.PYTEST, "FAILED tests/test_x.py::test_y", False),
        (runners.JEST, "  ● Test suite failed to run\n\n    SyntaxError: Unexpected token", True),
        (runners.JEST, "  ● refund \u203a needs approval", False),
        ("", "[build failed]", False),
    ],
    ids=[
        "gradle-task-failed",
        "gradle-execution-failed",
        "gradle-test-failed",
        "go-build-failed",
        "go-test-failed",
        "pytest-collection-error",
        "pytest-test-failed",
        "jest-suite-failed",
        "jest-test-failed",
        "unknown-runner",
    ],
)
def test_a_compile_error_is_told_apart_from_a_failing_test(runner, output, expected):
    assert runners.compile_error(runner, output) is expected


def test_expected_texts_and_failure_markers():
    output = "ok 1 - passes\nnot ok 2 - the limit"
    assert runners.missing_expectations(["the limit"], output) == []
    assert runners.missing_expectations(["not ok", "the limit"], output) == []
    assert runners.missing_expectations(["not ok", "passes"], output) == ["passes"]
    assert runners.missing_expectations(["absent"], output) == ["absent"]


def test_jest_failure_lines_exclude_suite_load_errors():
    output = "\n".join(
        [
            "FAIL  tests/refund.test.js",
            "  ● refund \u203a needs approval",
            "    expect(received).toBe(expected)",
            "  ● Test suite failed to run",
        ]
    )
    assert runners.failing_tests(runners.JEST, output) == ["● refund \u203a needs approval"]
