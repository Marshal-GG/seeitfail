"""Trying a break that is in no spec yet: the failures its run printed, as a spec expects them."""

from __future__ import annotations

import dataclasses
import json
import sys
import time

import pytest

from seeitfail import process, run, runners, spec, trial

from support import guarded, mutation, python

GO = """\
--- FAIL: TestCapped (0.01s)
    refunds_test.go:12: got 15
    --- FAIL: TestCapped/late (0.00s)
FAIL
"""
VITEST = """\
 FAIL  src/refunds.test.js > refund > caps the payment
AssertionError: expected 15 to be 10
"""
NODE_TAP = """\
TAP version 13
# Subtest: gives back part of a payment
ok 1 - gives back part of a payment
# Subtest: caps the payment
not ok 2 - caps the payment
"""
NODE_SPEC = """\
✔ gives back part of a payment (1.2ms)
✖ caps the payment (0.4ms)

✖ failing tests:

✖ caps the payment (0.4ms)
"""
DART = "00:01 +3 ~1 -1: test/refunds_test.dart: refunds caps the payment [E]\n"
FLUTTER = "00:12 +0 -1: F:/My Apps/shop/test/refunds_test.dart: caps the payment [E]\n"
DOTNET = "  Failed Refunds.Tests.RefundTest.Capped [1 s]\n"
SWIFT = (
    "Test Case 'RefundTests.testCapped' failed (0.002 seconds).\n"
    '✘ Test "caps the payment" failed after 0.001 seconds with 1 issue.\n'
)
PHPUNIT = "There were 2 failures:\n\n2) Tests\\RefundTest::testCapped\n"


@pytest.mark.parametrize(
    ("runner", "output", "expected"),
    [
        (
            runners.PYTEST,
            "FAILED tests/test_refunds.py::test_capped - assert 15 == 10\n",
            ("FAILED tests/test_refunds.py::test_capped",),
        ),
        (runners.GO, GO, ("--- FAIL: TestCapped", "--- FAIL: TestCapped/late")),
        (runners.VITEST, VITEST, ("FAIL  src/refunds.test.js > refund > caps the payment",)),
        (runners.NODE, NODE_TAP, ("caps the payment", "not ok")),
        (runners.NODE, NODE_SPEC, ("caps the payment", "✖")),
        (runners.DART, DART, ("refunds caps the payment [E]",)),
        (runners.FLUTTER, FLUTTER, ("caps the payment [E]",)),
        (runners.DOTNET, DOTNET, ("Failed Refunds.Tests.RefundTest.Capped",)),
        (
            runners.SWIFT,
            SWIFT,
            ("Test Case 'RefundTests.testCapped' failed", '✘ Test "caps the payment" failed'),
        ),
        (runners.PHPUNIT, PHPUNIT, ("Tests\\RefundTest::testCapped",)),
    ],
)
def test_a_failure_is_expected_without_what_changes_from_run_to_run(runner, output, expected):
    assert trial.expected(runner, output, ()) == expected
    # What is expected has to be there word for word, or the spec would never be met.
    assert runners.missing_expectations(expected, output) == []


def test_cargo_terse_failures_keep_only_the_requested_path():
    output = "tests::caps --- FAILED\ntests::caps_more --- FAILED\n"
    assert trial.expected(runners.CARGO, output, ["tests::caps"]) == ("tests::caps --- FAILED",)


def test_a_text_the_output_does_not_show_word_for_word_is_not_expected():
    # Without its duration, this name is nowhere in the output.
    assert trial.expected(runners.CARGO, "test takes (0.5s) at most ... FAILED\n", ()) == ()


def test_the_failures_behind_a_command_it_does_not_know_are_read_by_how_they_look():
    pytest_ = "FAILED tests/test_refunds.py::test_capped - assert 15 == 10\n"
    assert trial.expected("", pytest_, ()) == ("FAILED tests/test_refunds.py::test_capped",)
    assert trial.expected("", NODE_TAP, ()) == ("caps the payment", "not ok")
    assert trial.expected("", "make: *** [test] Error 1\n", ()) == ()


def test_a_mutation_tried_expects_the_failures_its_run_printed(tmp_path):
    root = guarded(tmp_path)
    failing = python(
        "text = open('guard.txt').read()\n"
        "print('FAILED test_x.py::test_limit - ' + text)\n"
        "raise SystemExit('limit = 3' not in text)"
    )
    tried = trial.attempt(mutation(cmd=failing), root)
    assert tried.verdict.kind == run.CAUGHT and tried.compiled
    assert tried.verdict.failures == ("FAILED test_x.py::test_limit - limit = 4",)
    assert tried.mutation.expect == ("FAILED test_x.py::test_limit",)
    assert 0 < tried.seconds < 60
    # Kept as it is, `run` catches it again.
    assert run.run_one(tried.mutation, root).kind == run.CAUGHT


def test_a_mutation_that_cannot_be_made_is_not_tried(tmp_path):
    root = guarded(tmp_path)
    tried = trial.attempt(mutation(old="limit = 9"), root)
    assert (tried.verdict.kind, tried.mutation.expect) == (run.SKIP, ())
    assert "is not in guard.txt" in tried.verdict.detail


def test_code_that_does_not_compile_is_told_from_a_failing_test(tmp_path):
    root = guarded(tmp_path)
    # A command it does not know, whose output holds what go prints for a broken build.
    broken = python("print('FAIL shop/billing [build failed]'); raise SystemExit(1)")
    tried = trial.attempt(mutation(cmd=broken), root)
    assert tried.verdict.kind == run.CAUGHT
    assert not tried.compiled


def test_another_runners_compile_error_in_a_known_ones_output_is_only_text(tmp_path):
    root = guarded(tmp_path)
    # The test failed, and its message holds what Vitest prints for a file it cannot parse.
    (root / "pytest.py").write_text(
        "print('FAILED test_x.py::test_parse - SyntaxError: bad input'); raise SystemExit(1)",
        encoding="utf-8",
    )
    tried = trial.attempt(mutation(cmd=(sys.executable, "-m", "pytest")), root)
    assert tried.compiled
    assert tried.mutation.expect == ("FAILED test_x.py::test_parse",)


def test_failures_read_from_reports_are_expected_by_the_names_the_output_shows(tmp_path):
    root = guarded(tmp_path)
    report = python(
        "import pathlib\n"
        "case = '<testcase name=\"{}\"><failure/></testcase>'\n"
        "body = case.format('capped()') + case.format('quiet()')\n"
        "pathlib.Path('report.xml').write_text('<testsuite>' + body + '</testsuite>')\n"
        "print('RefundTest > capped() did not hold')\n"
        "raise SystemExit(1)"
    )
    tried = trial.attempt(mutation(cmd=report, junit="report.xml"), root)
    assert tried.verdict.failures == ("capped()", "quiet()")
    assert tried.mutation.expect == ("capped()",)


def test_a_spec_written_reads_back_as_it_was(tmp_path):
    kept = mutation("a limit", cmd=("go", "test", "-run", "Test A"), expect=("--- FAIL: TestA",))
    for as_json, suffix in ((False, ".txt"), (True, ".json")):
        text = trial.render("Limits.", [kept], as_json=as_json)
        assert trial.needs_json(text) == as_json
        path = tmp_path / f"limits{suffix}"
        path.write_text(text, encoding="utf-8")
        assert spec.load(path, tmp_path).mutations == (kept,)
    assert json.loads(text)["about"] == "Limits."


def test_a_verdict_names_its_failures():
    outcome = process.Outcome(1, "FAILED a.py::x\nFAILED a.py::y\n", 0.1)
    verdict = run.judge(
        dataclasses.replace(mutation(), cmd=("pytest",)), None, outcome, time.time()
    )
    assert verdict.failures == ("FAILED a.py::x", "FAILED a.py::y")
