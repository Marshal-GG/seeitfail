"""What the module knows about each test runner's output."""

from __future__ import annotations

import json
import os
import time

import pytest

from seeitfail import process, runners, trial

from support import mutation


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


def _go_event(output: str) -> str:
    return json.dumps({"Action": "output", "Package": "shop", "Output": output + "\n"}) + "\n"


def test_go_test_is_read_through_its_json_events():
    failed = '{"Action":"start","Package":"shop"}\n' + "".join(
        _go_event(line) for line in ("=== RUN   TestCap", "--- FAIL: TestCap (0.00s)", "FAIL")
    )

    assert runners.failing_tests(runners.GO, failed) == ["--- FAIL: TestCap (0.00s)"]
    assert trial.expected(runners.GO, failed, ["TestCap"]) == ("--- FAIL: TestCap",)
    # A line that only looks like an event is kept as it is.
    assert runners.failing_tests(runners.GO, "{x}\n--- FAIL: TestCap (0.00s)\n")


@pytest.mark.parametrize(
    ("output", "ran"),
    [
        ("ok  \tshop\t0.002s\n", True),
        ("ok  \tshop\t(cached)\n", True),
        ("ok  \tshop\t0.002s [no tests to run]\n", False),
        ("?   \tshop\t[no test files]\n", False),
        (_go_event("=== RUN   TestCap") + _go_event("ok  \tshop\t0.002s"), True),
        (_go_event("ok  \tshop\t0.002s"), False),
    ],
    ids=["passed", "cached", "none", "no-files", "json", "json-none"],
)
def test_whether_go_test_ran_any_test(output, ran):
    assert runners.go_ran_a_test(output) == ran


def test_a_failing_subtest_of_pytest_is_a_failing_test(tmp_path):
    lines = [
        "SUBFAILED(rolled=False) tests/test_x.py::TestX::test_seek - assert 7 == 3",
        "SUBFAILED[two words] (i=1) tests/test_x.py::TestX::test_seek - assert 7 == 3",
        "SUBFAIL tests/test_x.py::TestX::test_seek - assert 7 == 3",
    ]
    output = "\n".join([*lines, "SUBFAILURES are listed above", "2 failed in 0.1s"])

    assert runners.failing_tests(runners.PYTEST, output) == lines

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_x.py").write_text("class TestX:\n    def test_read(self): ...\n")
    stale = mutation(cmd=("pytest",), expect=(lines[0].partition(" - ")[0],))
    assert runners.pytest_stale_names(stale, tmp_path) == [
        'no test or class is named "test_seek" in tests/test_x.py'
    ]


def _ended(output: str, problem: str = "") -> process.Outcome:
    return process.Outcome(None if problem else 1, output, 0.1, problem)


@pytest.mark.parametrize(
    ("cmd", "output", "said"),
    [
        (
            "npx jest a.test.js",
            "  ● refund \u203a caps\n\n  ● refund \u203a part\n\n  ● refund \u203a caps\n\n"
            "Ran all test suites matching /a.test.js/i.\n",
            "refund \u203a caps and 1 more",
        ),
        (
            "node --test a.test.js",
            "not ok 1 - caps\n# tests 1\n# duration_ms 224.569157\n",
            "caps",
        ),
        (
            "npx vitest run a.test.ts",
            " FAIL  a.test.ts > refund > caps\nError: no\n⎯⎯⎯[1/1]⎯\n",
            "a.test.ts > refund > caps",
        ),
        (
            "npx vitest run a.test.ts",
            " FAIL  a.test.ts [ a.test.ts ]\nReferenceError: x is not defined\n⎯⎯⎯[1/1]⎯\n",
            "ReferenceError: x is not defined",
        ),
        (
            "node --test a.test.js",
            "TAP version 13\n# error: unknown option\nnot ok 1 - a.test.js\n  ---\n"
            "  error: 'test failed'\n  ...\n# duration_ms 141.607616\n",
            "error: unknown option",
        ),
        (
            "node --test a.test.js",
            "TAP version 13\nnot ok 1 - a.test.js\n  ---\n  error: 'test failed'\n  ...\n"
            "# duration_ms 141.607616\n",
            "a.test.js ended before its tests did",
        ),
        ("make test", "building\nmake: *** [test] Error 2\n", "make: *** [test] Error 2"),
    ],
    ids=[
        "jest",
        "node",
        "vitest",
        "an-error-before-the-tests",
        "a-node-file-that-stopped",
        "a-node-file-that-stopped-in-silence",
        "neither",
    ],
)
def test_a_failed_run_says_which_tests_failed_or_its_error(cmd, output, said):
    assert runners.why(cmd, _ended(output)) == said


PYTEST_NAME = "E       NameError: name 'cap' is not defined\n"
FAILED = "FAILED tests/test_x.py::test_{} - x\n"


@pytest.mark.parametrize(
    ("runner", "output", "names"),
    [
        (runners.PYTEST, PYTEST_NAME + FAILED.format("a"), {"cap"}),
        (
            runners.PYTEST,
            "E   AttributeError: 'Fee' object has no attribute '_late'\n" + FAILED.format("a"),
            {"_late"},
        ),
        # A second test failed on a plain assert, whose line holds no error's name.
        (
            runners.PYTEST,
            PYTEST_NAME + "E       assert 1 == 2\n" + FAILED.format("a") + FAILED.format("b"),
            set(),
        ),
        (
            runners.PYTEST,
            PYTEST_NAME + "E       ValueError: no\n" + FAILED.format("a") + FAILED.format("b"),
            set(),
        ),
        (
            runners.VITEST,
            " FAIL  a.test.ts > a\n FAIL  a.test.ts > b\nReferenceError: cap is not defined\n",
            {"cap"},
        ),
        (runners.JEST, "  ● caps\n\n    TypeError: refunds.cap is not a function\n", {"cap"}),
        (
            runners.NODE,
            "    not ok 1 - caps\n      error: 'cap is not defined'\n"
            "not ok 1 - refunds\n  error: '1 subtest failed'\n",
            {"cap"},
        ),
        (
            runners.NODE,
            "not ok 1 - caps\n  error: 'cap is not defined'\n"
            "not ok 2 - part\n  error: |-\n    Expected values to be equal\n",
            set(),
        ),
        (runners.JEST, "  ● caps\n\n    expect(received).toBe(expected)\n", set()),
    ],
    ids=[
        "a-name",
        "an-attribute",
        "and-an-assert",
        "and-another-error",
        "vitest-once-for-all",
        "jest-a-function",
        "node",
        "node-and-a-value",
        "no-error",
    ],
)
def test_the_names_a_failing_run_says_are_not_there(runner, output, names):
    assert runners.missing_names(runner, output) == names


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a program without a signal")
def test_a_run_that_was_killed_says_so():
    assert process.Outcome(-9, "", 0.1).signal == "SIGKILL"
    assert runners.why("dart test", process.Outcome(-6, "", 0.1)) == "killed by SIGABRT"


def test_a_killed_run_is_told_by_the_signal_and_not_by_what_it_printed(monkeypatch):
    # Windows has no signals to read, so the one that ended the run is given.
    monkeypatch.setattr(process.Outcome, "signal", "SIGKILL")
    killed = process.Outcome(1, "Error: seen before\n", 0.1)

    assert runners.why("dart test", killed) == "killed by SIGKILL, as when memory runs out"


def test_a_run_that_was_stopped_says_so():
    assert runners.why("pytest", _ended("FAILED a.py::b", "still running")) == "still running"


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
        (runners.PYTEST, "ImportError while loading conftest '/a/conftest.py'.\nE   X", True),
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
            runners.VITEST,
            " FAIL  |web| a.test.ts [ a.test.ts ]\nError: Transform failed with 1 error:",
            True,
        ),
        (
            # The code a test checks may be a parser, which failed to read its input.
            runners.VITEST,
            " FAIL  parse.test.ts > parse > reads an import\nSyntaxError: Unexpected token",
            False,
        ),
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
        (
            runners.NODE,
            "# SyntaxError: Unexpected token '{'\n#     at compileSourceTextModule\n"
            "# Node.js v22.24.0\n# Subtest: refunds.test.mjs\nnot ok 1 - refunds.test.mjs",
            True,
        ),
        (
            runners.NODE,
            "RefundError: at import\n\nNode.js v22.24.0\n✖ refunds.test.mjs (282.0622ms)",
            True,
        ),
        (runners.NODE, "not ok 1 - a refund needs approval", False),
        (
            runners.DART,
            '00:00 +0 -1: loading test/refunds_test.dart [E]\n  Failed to load "test/refunds_test'
            ".dart\":\n  lib/refunds.dart:16:10: Error: A value of type 'Null' can't be returned",
            True,
        ),
        (
            runners.FLUTTER,
            '00:01 +0 -1: loading /shop/test/refunds_test.dart [E]\n  Failed to load "/shop/test'
            '/refunds_test.dart": Compilation failed',
            True,
        ),
        (runners.DART, "00:00 +0 -1: a refund needs approval [E]", False),
        ("", "[build failed]", False),
    ],
    ids=[
        "gradle-task-failed",
        "gradle-execution-failed",
        "gradle-test-failed",
        "go-build-failed",
        "go-test-failed",
        "pytest-collection-error",
        "pytest-conftest-error",
        "pytest-test-failed",
        "jest-suite-failed",
        "jest-test-failed",
        "vitest-syntax-error",
        "vitest-test-failed",
        "vitest-transform-error",
        "vitest-test-printed-a-syntax-error",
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
        "node-syntax-error",
        "node-stopped-at-import",
        "node-test-failed",
        "dart-load-error",
        "flutter-load-error",
        "dart-test-failed",
        "unknown-runner",
    ],
)
def test_a_compile_error_is_told_apart_from_a_failing_test(runner, output, expected):
    assert runners.compile_error(runner, output) is expected


def test_a_runner_that_builds_first_is_told_from_one_that_does_not():
    assert runners.builds("go test ./...") and runners.builds(["cargo", "test"])
    assert not runners.builds("pytest tests") and not runners.builds("make test")


def test_a_command_it_does_not_know_may_hold_any_runners_compile_error():
    assert runners.any_compile_error("go: building\nFAIL\texample.com/shop [build failed]\n")
    assert not runners.any_compile_error("--- FAIL: TestCapped (0.00s)\nmake: *** [test] Error 1")


def test_a_test_file_that_stopped_before_its_tests_is_no_failing_test():
    node = (
        "✖ caps the payment (0.4ms)\nnot ok 2 - reads refunds.mjs\n"
        "not ok 1 - refunds.test.mjs\n✖ web/refunds.spec.ts (267.6419ms)\n✖ failing tests:\n"
    )
    assert runners.failing_tests(runners.NODE, node) == [
        "✖ caps the payment (0.4ms)",
        "not ok 2 - reads refunds.mjs",
    ]
    dart = "00:00 +0 -1: loading test/refunds_test.dart [E]\n00:01 +0 -2: caps the payment [E]\n"
    for runner in (runners.DART, runners.FLUTTER):
        assert runners.failing_tests(runner, dart) == ["00:01 +0 -2: caps the payment [E]"]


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


def test_cargo_terse_output_names_each_test_that_failed():
    # Rust 1.100.1: a library's tests, run with --quiet, then the examples in its documentation.
    output = (
        "running 4 tests\n"
        "tests::checkout::caps --- FAILED\n"
        "tests::rejects_empty --- FAILED\n"
        ". 3/4\n"
        "tests::checkout::panics_right --- FAILED\n\n"
        "failures:\n\n"
        "---- tests::rejects_empty stdout ----\n"
        "checking a list - one --- FAILED\n\n"
        "thread 'tests::rejects_empty' (10992) panicked at src/lib.rs:29:9:\n\n"
        "failures:\n"
        "    tests::checkout::caps\n\n"
        "test result: FAILED. 1 passed; 3 failed; 0 ignored; 0 measured; 0 filtered out\n\n"
        "running 2 tests\n"
        "src/lib.rs - refund (line 9) --- FAILED\n"
        "src/lib.rs - (line 3) --- FAILED\n"
    )
    assert runners.failing_tests(runners.kind("cargo test --quiet"), output) == [
        "tests::checkout::caps --- FAILED",
        "tests::rejects_empty --- FAILED",
        "tests::checkout::panics_right --- FAILED",
        "src/lib.rs - refund (line 9) --- FAILED",
        "src/lib.rs - (line 3) --- FAILED",
    ]


def test_cargo_terse_failure_lines_keep_the_test_name():
    terse = "tests::refund_needs_approval --- FAILED"
    pretty = "test src/lib.rs - refund (line 2) ... FAILED"
    output = "\n".join(
        [terse, pretty, "test result: FAILED. 0 passed; 2 failed", "--- FAILED", "note --- FAILED!"]
    )
    assert runners.failing_tests(runners.CARGO, output) == [terse, pretty]
    assert runners.printed_by(terse) == runners.CARGO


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


def test_unittest_class_and_module_fixture_errors_are_not_test_failures():
    error = "ERROR: test_fault (test_demo.Case.test_fault)"
    similar = "ERROR: setUpClass_example (test_demo.Case.setUpClass_example)"
    output = "\n".join(
        [
            "ERROR: setUpClass (test_demo.Case)",
            "ERROR: tearDownClass (test_demo.Case)",
            error,
            "ERROR: setUpModule (test_demo)",
            "ERROR: tearDownModule (test_demo)",
            similar,
        ]
    )
    assert runners.failing_tests("unittest", output) == [error, similar]


def test_unittest_summary_is_no_test_behind_another_command():
    # A run of `make test` in which only setUpClass failed, as Python 3.11 prints it.
    output = (
        "E\n"
        "======================================================================\n"
        "ERROR: setUpClass (test_demo.Broken)\n"
        "----------------------------------------------------------------------\n"
        "RuntimeError: no database\n\n"
        "----------------------------------------------------------------------\n"
        "Ran 0 tests in 0.001s\n\n"
        "FAILED (errors=1)\n"
    )
    assert runners.failing_tests(runners.kind("make test"), output) == []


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


def test_bun_failure_names_and_load_errors():
    failed = (
        "bun test v1.5.0 (9749a871a)\n\n"
        "failing.test.ts:\n"
        "error: expect(received).toBe(expected)\n\n"
        "Expected: 2\nReceived: 1\n\n"
        "(fail) refund > caps [0.90ms]\n"
        "(pass) refund > fine [0.03ms]\n\n"
        " 1 pass\n 1 fail\n 2 expect() calls\n"
        "Ran 2 tests across 1 file. [38.00ms]\n"
    )
    compile_error = (
        "bun test v1.5.0 (9749a871a)\n\nbroken.test.ts:\n\n"
        "# Unhandled error between tests\n-------------------------------\n"
        'error: Expected identifier but found "="\n'
        "    at /tmp/broken.test.ts:2:26\n"
        "-------------------------------\n\n 0 pass\n 1 fail\n 1 error\n"
        "Ran 1 test across 1 file. [10.00ms]\n"
    )
    runtime_error = (
        "SyntaxError: intentional\n"
        "      at <anonymous> (/tmp/runtime.test.ts:2:67)\n"
        "(fail) throws SyntaxError [0.17ms]\n"
    )
    assert runners.kind("bun test failing.test.ts") == "bun test"
    assert runners.kind([r"C:\tools\bun.exe", "test", "test.ts"]) == "bun test"
    assert runners.kind("bun run test") == ""
    assert runners.failing_tests("bun test", failed) == ["(fail) refund > caps"]
    assert runners.why("bun test", _ended(failed)) == "refund > caps"
    assert trial.expected("bun test", failed, ["caps"]) == ("(fail) refund > caps",)
    colored = failed.replace("(fail)", "✗").replace("(pass)", "✓")
    assert runners.why("bun test", _ended(colored)) == "refund > caps"
    assert runners.failing_tests("bun test", compile_error) == []
    assert runners.compile_error("bun test", compile_error)
    assert not runners.compile_error("bun test", runtime_error)
    assert runners.why("bun test", _ended(runtime_error)) == "throws SyntaxError"


def test_a_build_that_failed_is_no_test_of_bun():
    # Behind a command it does not know, every runner's failure lines are read.
    unknown = runners.kind("npm test")
    assert runners.failing_tests(unknown, "✗ Build failed in 215ms\n") == []
    for line in ("(fail) refund > caps [0.90ms]", "✗ refund > caps [0.90ms]"):
        assert runners.failing_tests(unknown, line) == [line]
