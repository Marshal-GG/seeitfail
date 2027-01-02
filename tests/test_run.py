"""Running mutations: the verdicts, and the restore that has to happen whatever the verdict."""

from __future__ import annotations

import os
import pathlib
import signal
import subprocess
import sys
import time

import pytest

from seeitfail import cli, process, run

from support import GUARD, guarded, mutation, python, write_spec


def test_a_mutation_the_check_notices_is_caught_and_the_file_put_back(tmp_path):
    root = guarded(tmp_path)
    verdict = run.run_one(mutation(), root)
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_a_mutation_the_check_ignores_is_missed(tmp_path):
    root = guarded(tmp_path)
    verdict = run.run_one(mutation("other", "other = 1", "other = 2"), root)
    assert verdict.kind == run.MISSED, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_old_text_that_is_not_there_exactly_once_is_skipped(tmp_path):
    root = guarded(tmp_path, guard="x = 1\nx = 1\n")
    twice = run.run_one(mutation("twice", "x = 1", "x = 2"), root)
    absent = run.run_one(mutation("absent", "y = 1", "y = 2"), root)
    assert twice.kind == run.SKIP and "2 times" in twice.detail, twice
    assert absent.kind == run.SKIP and "is not in guard.txt" in absent.detail, absent


def test_a_missing_file_is_skipped(tmp_path):
    verdict = run.run_one(mutation(file="nowhere.txt"), tmp_path)
    assert verdict.kind == run.SKIP and "nowhere.txt" in verdict.detail, verdict


def test_a_command_that_never_started_is_skipped_not_caught(tmp_path):
    # It exits non-zero just like a failing test, having checked nothing.
    root = guarded(tmp_path)
    verdict = run.run_one(mutation(cmd="seeitfail-no-such-command-xyz --run"), root)
    assert verdict.kind == run.SKIP and "did not start" in verdict.detail, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_a_list_command_that_cannot_be_found_is_skipped_not_raised(tmp_path):
    root = guarded(tmp_path)
    verdict = run.run_one(mutation(cmd=("seeitfail-no-such-command-xyz", "--run")), root)
    assert verdict.kind == run.SKIP and "did not start" in verdict.detail, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_a_run_that_mentions_a_missing_command_is_judged_on_its_own_failure(tmp_path):
    # The test failed, and its message happens to hold the text a shell prints: it ran.
    root = guarded(tmp_path)
    verdict = run.run_one(
        mutation(
            cmd=python(
                "print('running the check')\n"
                "print('sh: 1: pytest: command not found')\n"
                "raise SystemExit(1)"
            )
        ),
        root,
    )
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_crlf_files_are_matched_and_put_back_byte_for_byte(tmp_path):
    root = guarded(tmp_path, guard="limit = 3\r\nother = 1\r\n")
    verdict = run.run_one(
        mutation("two lines", "limit = 3\nother = 1", "limit = 4\nother = 1"), root
    )
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "guard.txt").read_bytes() == b"limit = 3\r\nother = 1\r\n"


def test_a_failure_without_the_expected_text_is_the_wrong_reason(tmp_path):
    # This is how a mutation that breaks the build looks: a failure, but not
    # the one the check is about.
    root = guarded(tmp_path)
    verdict = run.run_one(mutation(expect=("FAILED test_limit_is_three",)), root)
    assert verdict.kind == run.WRONG_REASON, verdict
    assert (root / "guard.txt").read_text() == GUARD


def test_the_named_failure_is_a_catch(tmp_path):
    root = guarded(tmp_path)
    (root / "check.py").write_text(
        "import pathlib, sys\n"
        "if 'limit = 3' not in pathlib.Path('guard.txt').read_text():\n"
        "    print('FAILED test_limit_is_three')\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )
    verdict = run.run_one(mutation(expect=("FAILED test_limit_is_three",)), root)
    assert verdict.kind == run.CAUGHT, verdict


def test_a_coloured_failure_line_is_matched_as_plain_text(tmp_path):
    # dart test's line for a failing test, as it prints it with colour on.
    root = guarded(tmp_path)
    (root / "check.py").write_text(
        "import pathlib, sys\n"
        "if 'limit = 3' not in pathlib.Path('guard.txt').read_text():\n"
        "    print('\\x1b[32m+0\\x1b[0m\\x1b[31m -1\\x1b[0m: '\n"
        "          'the limit is three \\x1b[1m\\x1b[31m[E]\\x1b[0m')\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )
    verdict = run.run_one(mutation(expect=("the limit is three [E]",)), root)
    assert verdict.kind == run.CAUGHT, verdict


def _node_report(root: pathlib.Path, report: str) -> None:
    """A check that prints Node's TAP [report] and fails when the guard is broken."""
    (root / "check.py").write_text(
        "import pathlib, sys\n"
        "if 'limit = 3' not in pathlib.Path('guard.txt').read_text():\n"
        f"    print({report!r})\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )


def test_a_named_node_test_that_passed_beside_another_failing_is_the_wrong_reason(tmp_path):
    # Node prints every test's name, passed or failed: read as two separate
    # texts, "not ok" and the name would both be there whenever any test failed.
    root = guarded(tmp_path)
    _node_report(root, "ok 1 - the limit is three\nnot ok 2 - another test")
    verdict = run.run_one(mutation(expect=("not ok", "the limit is three")), root)
    assert verdict.kind == run.WRONG_REASON, verdict


def test_a_named_node_test_that_failed_is_a_catch(tmp_path):
    root = guarded(tmp_path)
    _node_report(root, "ok 1 - another test\nnot ok 2 - the limit is three")
    verdict = run.run_one(mutation(expect=("not ok", "the limit is three")), root)
    assert verdict.kind == run.CAUGHT, verdict


def test_the_mutated_bytecode_is_not_left_behind(tmp_path, monkeypatch):
    # The same size as the line it replaces, and put back well within a
    # second: a written .pyc would go on holding the mutation.  Cleared first,
    # because a run of these tests under seeitfail sets it for its children.
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    (tmp_path / "guard.py").write_text("LIMIT = 3\n", encoding="utf-8")
    broken = mutation(
        file="guard.py",
        old="LIMIT = 3",
        new="LIMIT = 4",
        cmd=python("import sys, guard; sys.exit(guard.LIMIT != 3)"),
    )
    assert run.run_one(broken, tmp_path).kind == run.CAUGHT
    assert not (tmp_path / "__pycache__").exists()


def test_a_command_already_failing_is_never_run_mutated(tmp_path):
    # Red before anything was broken, so every mutation of it would look
    # caught.  The spy records what guard.txt said each time it ran.
    root = guarded(tmp_path)
    spy = python(
        "import pathlib, sys\n"
        "seen = pathlib.Path('seen.txt')\n"
        "text = pathlib.Path('guard.txt').read_text()\n"
        "seen.write_text((seen.read_text() if seen.exists() else '') + text)\n"
        "sys.exit(1)\n"
    )
    spec = _spec(root, mutation(cmd=spy))
    [verdict] = run.run_spec(spec)
    assert verdict.kind == run.SKIP and "fails even without the mutation" in verdict.detail
    assert (root / "seen.txt").read_text() == GUARD


def test_whatever_the_command_builds_is_rebuilt_from_the_restored_code(tmp_path):
    # The command "compiles" guard.txt into build.txt and checks what it built.
    # Without a closing run, build.txt would keep the mutant.
    root = guarded(tmp_path)
    build = python(
        "import pathlib, sys\n"
        "text = pathlib.Path('guard.txt').read_text()\n"
        "pathlib.Path('build.txt').write_text(text)\n"
        "sys.exit(0 if 'limit = 3' in text else 1)\n"
    )
    [verdict] = run.run_spec(_spec(root, mutation(cmd=build)))
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "build.txt").read_text() == GUARD


def test_a_command_failing_on_the_restored_code_fails_the_run(tmp_path, monkeypatch):
    # Passes on its first run only: only the closing run sees it fail.
    root = guarded(tmp_path)
    once = python(
        "import pathlib, sys\n"
        "runs = pathlib.Path('runs.txt')\n"
        "n = int(runs.read_text()) + 1 if runs.exists() else 1\n"
        "runs.write_text(str(n))\n"
        "sys.exit(0 if n == 1 else 1)\n"
    )
    verdicts = run.run_spec(_spec(root, mutation(cmd=once)))
    assert [v.kind for v in verdicts] == [run.CAUGHT, run.UNRESTORED], verdicts

    (root / "runs.txt").unlink()
    path = write_spec(root / "spec.json", mutation(cmd=once))
    assert cli.main(["run", str(path), "--root", str(root)]) == 1


# Stands in for pytest: `python -m pytest` run in the folder imports this
# file before the real one, and it counts its runs.
COUNTING_PYTEST = (
    "import pathlib, sys\n"
    "runs = pathlib.Path('runs.txt')\n"
    "runs.write_text(str(int(runs.read_text()) + 1 if runs.exists() else 1))\n"
    "sys.exit(0 if 'limit = 3' in pathlib.Path('guard.txt').read_text() else 1)\n"
)


def test_a_runner_that_keeps_nothing_built_does_not_run_again_after_the_restore(tmp_path):
    # pytest builds nothing that could hold the break, so the file reading
    # back byte for byte proves the restore: a clean run and the broken one.
    root = guarded(tmp_path)
    (root / "pytest.py").write_text(COUNTING_PYTEST, encoding="utf-8")
    [verdict] = run.run_spec(_spec(root, mutation(cmd=(sys.executable, "-m", "pytest"))))
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "runs.txt").read_text() == "2"


def test_a_shell_command_runs_again_after_the_restore_whatever_it_runs(tmp_path):
    # A shell command may build something on the way, so it runs a third time.
    root = guarded(tmp_path)
    (root / "pytest.py").write_text(COUNTING_PYTEST, encoding="utf-8")
    [verdict] = run.run_spec(_spec(root, mutation(cmd=f'"{sys.executable}" -m pytest')))
    assert verdict.kind == run.CAUGHT, verdict
    assert (root / "runs.txt").read_text() == "3"


def test_the_exit_status_is_a_pass_only_when_everything_was_caught(tmp_path):
    root = guarded(tmp_path)
    path = write_spec(
        root / "spec.json", mutation("limit"), mutation("other", "other = 1", "other = 2")
    )
    assert cli.main(["run", str(path), "--root", str(root), "--only", "limit"]) == 0
    assert cli.main(["run", str(path), "--root", str(root)]) == 1


def test_junit_reports_name_the_failing_tests(tmp_path):
    root = guarded(tmp_path)
    report = python(
        "import pathlib, sys\n"
        "if 'limit = 3' in pathlib.Path('guard.txt').read_text(): sys.exit(0)\n"
        "out = pathlib.Path('reports'); out.mkdir(exist_ok=True)\n"
        "(out / 'TEST-x.xml').write_text('<testsuite><testcase classname=\"C\" "
        'name="limit_is_three"><failure/></testcase></testsuite>\')\n'
        "sys.exit(1)\n"
    )
    verdict = run.run_one(mutation(cmd=report, junit="reports/*.xml"), root)
    assert verdict.kind == run.CAUGHT and verdict.detail == "limit_is_three", verdict


def test_a_failed_run_that_wrote_no_junit_report_is_skipped(tmp_path):
    root = guarded(tmp_path)
    verdict = run.run_one(mutation(junit="reports/*.xml"), root)
    assert verdict.kind == run.SKIP and "no JUnit report" in verdict.detail, verdict


def test_junit_reports_from_an_earlier_run_do_not_count(tmp_path):
    root = guarded(tmp_path)
    (root / "reports").mkdir()
    old = root / "reports" / "TEST-old.xml"
    old.write_text('<testsuite><testcase name="t"><failure/></testcase></testsuite>')
    an_hour_ago = time.time() - 3600
    os.utime(old, (an_hour_ago, an_hour_ago))
    verdict = run.run_one(mutation(junit="reports/*.xml"), root)
    assert verdict.kind == run.SKIP and "no JUnit report" in verdict.detail, verdict


def test_maven_reads_surefire_reports_without_a_junit_pattern(tmp_path):
    root = guarded(tmp_path)
    out_dir = root / "target" / "surefire-reports"
    out_dir.mkdir(parents=True)
    report = out_dir / "TEST-RefundTest.xml"
    report.write_text(
        '<testsuite><testcase classname="RefundTest" name="needsApproval">'
        "<failure/></testcase></testsuite>"
    )
    outcome = run.process.Outcome(code=1, output="[ERROR] Tests run: 1, Failures: 1", seconds=0.1)
    verdict = run.judge(
        mutation(cmd="mvn test -Dtest=RefundTest"), root, outcome, started=time.time() - 5
    )
    assert verdict.kind == run.CAUGHT and verdict.detail == "needsApproval", verdict


def _spec(root: pathlib.Path, *mutations):
    from seeitfail.spec import Spec

    return Spec(path=root / "spec.json", root=root, mutations=mutations)


# A check that hangs when its guard is broken, as a loop under a fake clock
# does, after starting a child that outlives it unless the whole tree is
# stopped, as a test runner's VM would.  It ends by itself after 20 s.
_HANGS = """
import pathlib, subprocess, sys, time
if "limit = 3" in pathlib.Path("guard.txt").read_text():
    sys.exit(0)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
pathlib.Path("child.pid").write_text(str(child.pid))
time.sleep(20)
sys.exit(1)
"""


def _alive(pid: int) -> bool:
    if os.name == "nt":
        listed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False
        ).stdout
        return str(pid) in listed
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = pathlib.Path(f"/proc/{pid}/stat")
    return not stat.exists() or stat.read_text().split()[2] != "Z"


def _gone_soon(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    return not _alive(pid)


def _hanging(tmp_path: pathlib.Path, **fields):
    root = guarded(tmp_path)
    (root / "hangs.py").write_text(_HANGS, encoding="utf-8")
    return root, mutation(cmd=(sys.executable, "hangs.py"), **fields)


def test_a_mutated_run_that_hangs_is_stopped_with_everything_it_started(tmp_path):
    root, hung = _hanging(tmp_path, timeout=3)
    began = time.monotonic()
    verdict = run.run_one(hung, root)
    assert verdict.kind == run.SKIP and "still running after 3 s" in verdict.detail, verdict
    assert time.monotonic() - began < 15
    assert (root / "guard.txt").read_text() == GUARD
    assert _gone_soon(int((root / "child.pid").read_text())), "its child outlived it"


def test_a_mutated_run_is_bounded_by_its_clean_run(tmp_path, monkeypatch):
    # No timeout in the spec: five times the clean run, and at least the
    # floor, which this test lowers.
    root, hung = _hanging(tmp_path)
    monkeypatch.setattr(run, "HANG_FLOOR", 2.0)
    verdicts = run.run_spec(_spec(root, hung))
    assert verdicts[0].kind == run.SKIP and "still running" in verdicts[0].detail, verdicts
    assert _gone_soon(int((root / "child.pid").read_text()))


def test_a_mutated_run_gets_five_times_its_clean_run_and_at_least_five_minutes():
    assert run.hang_limit(None) is None
    assert run.hang_limit(10) == 300
    assert run.hang_limit(100) == 500


def test_a_report_survives_output_its_console_cannot_show(tmp_path):
    # A failure's output is echoed back.  On a cp1252 console, one character it
    # lacks used to end the run before the summary.  The child writes bytes,
    # not print(): it inherits the cp1252 setting and would fail first.
    root = guarded(tmp_path)
    noisy = python(
        "import sys; sys.stdout.buffer.write('FAILED \\ufffd \\u2713\\n'.encode('utf-8')); "
        "sys.exit(0 if 'limit = 3' in open('guard.txt').read() else 1)"
    )
    path = write_spec(root / "spec.json", mutation(cmd=noisy))
    proc = subprocess.run(
        [sys.executable, "-m", "seeitfail", "run", str(path), "--root", str(root)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    out = proc.stdout.decode("cp1252", errors="replace")
    assert proc.returncode == 0, proc.stderr.decode("cp1252", errors="replace")
    assert "1 of 1 caught" in out


def test_what_fails_after_the_file_was_changed_is_not_called_unchangeable(tmp_path, monkeypatch):
    root = guarded(tmp_path)

    def full(*args: object, **kept: object) -> process.Outcome:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(process, "run", full)
    with pytest.raises(OSError, match="No space left"):
        run.against(mutation(), root)
    assert (root / "guard.txt").read_text() == GUARD


@pytest.mark.skipif(os.name == "nt", reason="SIGTERM is how Linux and macOS end a job")
def test_a_run_ended_by_sigterm_puts_the_file_back(tmp_path):
    root = guarded(tmp_path)
    slow = mutation(cmd=python("import time; time.sleep(60)"))
    path = write_spec(root / "spec.json", slow)
    proc = subprocess.Popen(
        [sys.executable, "-m", "seeitfail", "run", str(path), "--root", str(root), "--no-baseline"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.monotonic() + 20
    while (root / "guard.txt").read_text() == GUARD and time.monotonic() < deadline:
        time.sleep(0.1)
    assert (root / "guard.txt").read_text() != GUARD, "the mutation was never applied"
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=20) == 130
    assert (root / "guard.txt").read_text() == GUARD


def test_fail_fast_skips_other_os_and_restores_before_stopping(tmp_path, monkeypatch, capsys):
    root = guarded(tmp_path)
    other_os = "linux" if run.this_system() != "linux" else "windows"
    path = write_spec(
        root / "spec.json",
        mutation("other OS", os=(other_os,)),
        mutation("caught"),
        mutation("missed", old="other = 1", new="other = 2"),
        mutation("later"),
    )
    assert cli.main(["run", str(path), "--root", str(root), "--fail-fast"]) == 1
    assert (root / "guard.txt").read_text() == GUARD
    output = capsys.readouterr().out
    assert "MISSED missed" in output
    assert "1 not run" in output
    assert "CAUGHT later" not in output
