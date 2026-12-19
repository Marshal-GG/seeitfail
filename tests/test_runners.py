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
        ("vitest run refunds.spec.mjs", runners.VITEST),
        (["npx", "vitest", "run"], runners.VITEST),
        ("cargo test refund_needs_approval", runners.CARGO),
        (["cargo", "test"], runners.CARGO),
        ("rspec spec/refund_spec.rb", runners.RSPEC),
        (["bundle", "exec", "rspec", "spec/refund_spec.rb"], runners.RSPEC),
        ("mvn test", runners.MAVEN),
        (["./mvnw", "test"], runners.MAVEN),
        (r".\mvnw.cmd test", runners.MAVEN),
        pytest.param("dotnet test", runners.DOTNET, id="dotnet"),
        pytest.param(["dotnet.exe", "test"], runners.DOTNET, id="dotnet-exe"),
        pytest.param("swift test", runners.SWIFT, id="swift"),
        pytest.param(["swift", "test"], runners.SWIFT, id="swift-array"),
        ("phpunit", runners.PHPUNIT),
        ("vendor/bin/phpunit", runners.PHPUNIT),
        ('sh -c "cd app && flutter test"', runners.FLUTTER),
        ("npm test", ""),
        ("node script.js", ""),
    ],
)
def test_the_runner_a_command_runs(cmd, expected):
    assert runners.kind(cmd) == expected


@pytest.mark.parametrize(
    "cmd",
    [
        pytest.param(("pytest", "-q", "tests/test_refunds.py"), id="pytest"),
        pytest.param(("python3.12", "-m", "pytest", "tests"), id="python-m-pytest"),
        pytest.param(("go", "test", "./billing", "-run", "^TestRefund$"), id="go-test"),
        pytest.param(("node", "--experimental-strip-types", "--test", "test/"), id="node-test"),
        pytest.param(("npx", "jest", "refunds"), id="npx-jest"),
        pytest.param(("vitest", "run"), id="vitest"),
    ],
)
def test_a_runner_that_keeps_nothing_built_is_not_run_again_after_the_restore(cmd):
    assert not runners.restore_run_needed(cmd)


@pytest.mark.parametrize(
    "cmd",
    [
        pytest.param("pytest -q tests/test_refunds.py", id="shell"),
        pytest.param(("sh", "-c", "pytest -q"), id="sh-c"),
        pytest.param(("uv", "run", "pytest"), id="uv-run"),
        pytest.param(("npm", "run", "jest"), id="npm-run"),
        pytest.param(("node", "build.js", "--test"), id="node-script"),
        pytest.param(("go", "run", "./tools/check", "test"), id="go-run"),
        pytest.param(("rspec", "spec/refund_spec.rb"), id="rspec"),
        pytest.param(("cargo", "test"), id="cargo-test"),
        pytest.param(("make", "test"), id="make"),
    ],
)
def test_any_other_command_runs_again_after_the_restore(cmd):
    assert runners.restore_run_needed(cmd)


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
        (
            runners.VITEST,
            "FAIL  refunds.spec.mjs [ refunds.spec.mjs ]\nSyntaxError: Unexpected token",
            True,
        ),
        (runners.VITEST, " FAIL  refunds.spec.mjs > refund > needs approval", False),
        (
            runners.CARGO,
            "error[E0277]: cannot add `&str` to `u32`\n"
            "error: could not compile `refunds` (lib test) due to 1 previous error",
            True,
        ),
        (runners.CARGO, "test tests::refund_needs_approval ... FAILED", False),
        (runners.RSPEC, "An error occurred while loading ./spec/refund_spec.rb.", True),
        (runners.RSPEC, "rspec ./spec/refund_spec.rb:4 # refund needs approval", False),
        (runners.MAVEN, "[ERROR] COMPILATION ERROR : \n[ERROR] /src/Refund.java:[4,1] ...", True),
        (runners.MAVEN, "[ERROR] Failures: \n[ERROR]   RefundTest.needsApproval", False),
        (
            runners.DOTNET,
            r"Refunds.Tests\Broken.cs(2,31): error CS0029: "
            "Cannot implicitly convert type 'string' to 'int'",
            True,
        ),
        (
            runners.DOTNET,
            "  Failed Refunds.Tests.RefundTest.NeedsApproval [137 ms]",
            False,
        ),
        (
            runners.SWIFT,
            "error: emit-module command failed with exit code 1 (use -v to see invocation)",
            True,
        ),
        (
            runners.SWIFT,
            "error: compile command failed due to signal 9",
            True,
        ),
        (
            runners.SWIFT,
            "/Tests/RefundTests.swift:5:3: error: -[RefundTests testNeedsApproval]: "
            "XCTAssertEqual failed",
            False,
        ),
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
        "vitest-syntax-error",
        "vitest-test-failed",
        "cargo-compile-error",
        "cargo-test-failed",
        "rspec-load-error",
        "rspec-example-failed",
        "maven-compile-error",
        "maven-test-failed",
        "dotnet-compile-error",
        "dotnet-test-failed",
        "swift-compile-driver-error",
        "swift-compiler-command-error",
        "swift-test-assertion-failure",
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


def test_vitest_failure_lines_require_file_and_test_name():
    output = "\n".join(
        [
            " FAIL  refunds.spec.mjs > refund > needs approval",
            "AssertionError: expected false to be true",
            " FAIL  broken.spec.mjs [ broken.spec.mjs ]",
        ]
    )
    assert runners.failing_tests(runners.VITEST, output) == [
        "FAIL  refunds.spec.mjs > refund > needs approval"
    ]


def test_cargo_failure_lines_match_individual_failed_tests():
    output = "\n".join(
        [
            "running 2 tests",
            "test tests::passing_case ... ok",
            "test tests::refund_needs_approval ... FAILED",
            "test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out",
        ]
    )
    assert runners.failing_tests(runners.CARGO, output) == [
        "test tests::refund_needs_approval ... FAILED"
    ]


def test_rspec_failure_lines_match_failed_examples():
    output = "\n".join(
        [
            "Failed examples:",
            "",
            "rspec ./spec/refund_spec.rb:4 # refund needs approval",
            "rspec --seed 1234",
        ]
    )
    assert runners.failing_tests(runners.RSPEC, output) == [
        "rspec ./spec/refund_spec.rb:4 # refund needs approval"
    ]


def test_dotnet_failure_lines_match_named_tests_but_not_summary():
    output = "\n".join(
        [
            "  Failed Refunds.Tests.RefundTest.NeedsApproval [137 ms]",
            "  Failed Refunds.Tests.RefundTest.OtherCase [1.2 s]",
            "Failed!  - Failed:     2, Passed:     1, Skipped:     0, Total:     3, "
            "Duration: 174 ms - Refunds.Tests.dll (net10.0)",
        ]
    )
    assert runners.failing_tests(runners.DOTNET, output) == [
        "Failed Refunds.Tests.RefundTest.NeedsApproval [137 ms]",
        "Failed Refunds.Tests.RefundTest.OtherCase [1.2 s]",
    ]


def test_swift_failure_lines_match_xctest_and_swift_testing():
    output = "\n".join(
        [
            "Test Case 'RefundTests.testNeedsApproval' failed (0.001 seconds).",
            "Test Case 'RefundTests.testOther' passed (0.001 seconds).",
            "✘ Test needsApproval() failed after 0.001 seconds.",
            "✔ Test otherCase() passed after 0.001 seconds.",
        ]
    )
    assert runners.failing_tests(runners.SWIFT, output) == [
        "Test Case 'RefundTests.testNeedsApproval' failed (0.001 seconds).",
        "✘ Test needsApproval() failed after 0.001 seconds.",
    ]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["python", "-m", "unittest", "discover"], "unittest"),
        (["python3", "-m", "unittest"], "unittest"),
        ([r"C:\venv\Scripts\python.exe", "-m", "unittest"], "unittest"),
        (["python3", "unittest.py"], ""),
    ],
    ids=["python-unittest", "python3-unittest", "windows-unittest", "script-not-unittest"],
)
def test_unittest_module_command(command, expected):
    assert runners.kind(command) == expected


def test_unittest_failure_lines_exclude_loader_placeholders_and_summaries():
    failure = "FAIL: test_needs_approval (tests.refunds.RefundTest.test_needs_approval)"
    error = "ERROR: test_fault (tests.refunds.RefundTest.test_fault)"
    output = "\n".join(
        [
            failure,
            error,
            "ERROR: tests.broken (unittest.loader._FailedTest.tests.broken)",
            # Python 3.10 and older name the placeholder without the test.
            "ERROR: broken (unittest.loader._FailedTest)",
            "FAILED (failures=1, errors=2)",
        ]
    )
    assert runners.failing_tests("unittest", output) == [failure, error]


def test_unittest_module_import_errors_are_not_test_failures():
    output = (
        "ERROR: tests.broken (unittest.loader._FailedTest.tests.broken)\n"
        "ImportError: Failed to import test module: tests.broken\n"
        "SyntaxError: invalid syntax"
    )
    assert runners.compile_error("unittest", output)
    assert not runners.compile_error(
        "unittest", "ERROR: test_fault (tests.refunds.RefundTest.test_fault)\nRuntimeError: oops"
    )


def test_phpunit_names_the_failing_test():
    # Output excerpt from PHPUnit 12.5.50.
    output = r"""
There was 1 failure:

1) Tests\RefundTest::testNeedsApproval
Failed asserting that false is true.

FAILURES!
Tests: 1, Assertions: 1, Failures: 1.
"""

    assert runners.failing_tests(runners.PHPUNIT, output) == [
        r"1) Tests\RefundTest::testNeedsApproval",
    ]
    assert not runners.compile_error(runners.PHPUNIT, output)


def test_phpunit_names_multiple_failing_tests():
    # Output excerpt from PHPUnit 12.5.50.
    output = r"""
There were 2 failures:

1) Tests\RefundTest::testNeedsApproval
Failed asserting that false is true.

2) Tests\RefundTest::testRefundAmount
Failed asserting that 10 is identical to 20.

FAILURES!
Tests: 2, Assertions: 2, Failures: 2.
"""

    assert runners.failing_tests(runners.PHPUNIT, output) == [
        r"1) Tests\RefundTest::testNeedsApproval",
        r"2) Tests\RefundTest::testRefundAmount",
    ]


@pytest.mark.parametrize(
    ("numbered", "named"),
    [
        pytest.param(
            r"1) Tests\RefundTest::testAmount with data set #0",
            r'2) Tests\RefundTest::testAmount with data set "large amount"',
            id="phpunit-10.5.0",
        ),
        pytest.param(
            r"1) Tests\RefundTest::testAmount with data set #0 (1, 2)",
            r'2) Tests\RefundTest::testAmount with data set "large amount" (100, 200)',
            id="phpunit-11.5.0",
        ),
        pytest.param(
            r"1) Tests\RefundTest::testAmount#0 with data (1, 2)",
            r"2) Tests\RefundTest::testAmount@large amount with data (100, 200)",
            id="phpunit-12.5.50",
        ),
    ],
)
def test_phpunit_names_failing_data_sets(numbered, named):
    # Failure headings from the same data provider run on three PHPUnit versions.
    output = f"There were 2 failures:\n\n{numbered}\n\n{named}\n"

    assert runners.failing_tests(runners.PHPUNIT, output) == [numbered, named]


def test_phpunit_does_not_name_passing_tests():
    # Output excerpt from PHPUnit 12.5.50.
    output = """
..                                                                  2 / 2 (100%)

OK (2 tests, 2 assertions)
"""

    assert runners.failing_tests(runners.PHPUNIT, output) == []


def test_phpunit_parse_error_is_not_a_test_failure():
    # Output excerpt from PHPUnit 12.5.50.
    output = r"""
There was 1 error:

1) Tests\RefundTest::testNeedsApproval
ParseError: syntax error, unexpected token ";"

ERRORS!
Tests: 1, Assertions: 0, Errors: 1.
"""

    assert runners.compile_error(runners.PHPUNIT, output)


def test_phpunit_fatal_error_is_not_a_test_failure():
    # Output excerpt from PHPUnit 12.5.50, with local paths shortened.
    output = (
        r"Fatal error: Cannot redeclare function Tests\needsApproval() "
        "(previously declared in Refund.php:5) in Refund.php on line 10\n"
    )

    assert runners.compile_error(runners.PHPUNIT, output)


def test_phpunit_runtime_error_is_not_a_compile_error():
    # Output excerpt from PHPUnit 12.5.50.
    output = r"""
There was 1 error:

1) Tests\RefundTest::testNeedsApproval
Error: Class "Tests\MissingParent" not found

ERRORS!
Tests: 1, Assertions: 0, Errors: 1.
"""

    assert not runners.compile_error(runners.PHPUNIT, output)


def test_phpunit_failure_lines_require_class_and_method():
    output = r"""
1) Some unrelated message
2) Tests\RefundTest
3) Tests\RefundTest::testNeedsApproval
4) Tests\RefundTest::testAmount with data set missing quotes
5) Tests\RefundTest::testAmount returned false
"""

    assert runners.failing_tests(runners.PHPUNIT, output) == [
        r"3) Tests\RefundTest::testNeedsApproval",
    ]
