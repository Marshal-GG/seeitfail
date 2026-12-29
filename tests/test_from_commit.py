"""from-commit: the spec that keeps a fix guarded, from undoing the fix in a real git commit."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

from seeitfail import cli, from_commit, process, run, runners, spec, trial
from seeitfail.diff import Change, ChangeError

from support import commit, git

PYTEST = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider")
CMD = " ".join(f'"{word}"' for word in PYTEST)

CODE = "def refund(amount, paid):\n    return amount\n"
FIXED = "def refund(amount, paid):\n    if amount > paid:\n        return paid\n    return amount\n"
TEST = "from refunds import refund\n\n\ndef test_part():\n    assert refund(5, 10) == 5\n"
CAPPED = "\n\ndef test_capped():\n    assert refund(15, 10) == 10\n"


def repo(
    tmp_path: pathlib.Path,
    fix: dict[str, str | bytes | None],
    before: dict[str, str | bytes | None] | None = None,
) -> pathlib.Path:
    """A repository holding the refunds code and its test, then a commit that applies [fix]."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    start = {
        "pytest.ini": "[pytest]\npythonpath = .\n",
        "refunds.py": CODE,
        "tests/test_refunds.py": TEST,
    }
    commit(root, {**start, **(before or {})}, "refunds")
    commit(root, fix, "refunds: never give back more than was paid")
    return root


def build(root: pathlib.Path, prefix: tuple[str, ...] = PYTEST) -> from_commit.Result:
    return from_commit.build(root, "HEAD", prefix=prefix)


def test_a_fix_becomes_a_spec_that_run_catches(tmp_path, capsys):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    out = tmp_path / "guard.txt"

    assert (
        cli.main(["from-commit", "HEAD", "--root", str(root), "--cmd", CMD, "--out", str(out)]) == 0
    )

    loaded = spec.load(out, root)
    (mutation,) = loaded.mutations
    assert mutation.file == "refunds.py"
    assert mutation.old == "def refund(amount, paid):\n    if amount > paid:\n        return paid"
    assert mutation.new == "def refund(amount, paid):"
    assert mutation.expect == ("FAILED tests/test_refunds.py::test_capped",)
    # Only the commit's own test runs.
    assert mutation.cmd[-1] == "tests/test_refunds.py::test_capped"
    assert git(root, "status", "--porcelain") == ""
    capsys.readouterr()
    assert cli.main(["run", str(out), "--root", str(root)]) == 0
    assert "1 of 1 caught" in capsys.readouterr().out


def test_test_files_and_docs_are_never_undone(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "tests/test_refunds.py": TEST + CAPPED,
            "docs/refunds.md": "Refunds are capped.\n",
        },
    )

    result = build(root)

    assert {item.file for item in result.outcomes} == {"refunds.py"}
    assert sorted(result.skipped) == [
        "docs/refunds.md: not code",
        "tests/test_refunds.py: a test file",
    ]


def test_a_hunk_no_test_notices_is_reported_not_written(tmp_path, capsys):
    header = "# Refunds.\n" + "".join(f"# line {n}\n" for n in range(8))
    changed = "# Refunds, capped.\n" + header.partition("\n")[2]
    root = repo(
        tmp_path,
        {"refunds.py": changed + FIXED, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": header + CODE},
    )

    assert cli.main(["from-commit", "HEAD", "--root", str(root), "--cmd", CMD]) == 1

    captured = capsys.readouterr()
    assert "NOT WRITTEN refunds.py, line 1: undoing it fails none of the commit's tests" in (
        captured.err
    )
    assert "1 of 2 code hunks guarded" in captured.err
    assert "# Refunds" not in captured.out
    assert "if amount > paid:" in captured.out


def test_a_run_where_no_test_of_the_commit_fails_is_not_written(tmp_path):
    # Without the fix the module ends the run as it is loaded, before any test.
    broken = "import os\n\nos._exit(3)\n\n" + CODE
    root = repo(
        tmp_path,
        {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": broken, "tests/conftest.py": "import refunds\n"},
    )

    result = build(root)

    assert not result.mutations
    assert result.outcomes[0].reason == ("the run failed, but named no failing test: exit code 3")


def test_a_fix_whose_undoing_stops_the_code_compiling_is_not_written(tmp_path):
    # A new test file runs whole, so its collection error would otherwise read as a failure.
    root = repo(
        tmp_path,
        {"refunds.py": FIXED, "tests/test_capped.py": "from refunds import refund\n" + CAPPED},
        before={"refunds.py": "def refund(amount, paid)\n    return amount\n"},
    )

    result = build(root)

    assert not result.mutations
    assert "does not compile" in result.outcomes[0].reason


CAP = "def cap(amount, paid):\n    return min(amount, paid)\n"
AROUND = "\n\n# Money goes back to whoever paid it.\n" + "FEES = ()\n" * 7 + "\n\n"


def test_a_hunk_that_only_takes_a_name_away_is_not_written(tmp_path):
    calls = "def refund(amount, paid):\n    return cap(amount, paid)\n"
    root = repo(
        tmp_path,
        {"refunds.py": CAP + AROUND + calls, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": AROUND + CODE},
    )

    helper, call = build(root).outcomes

    assert helper.reason == (
        "undoing it alone leaves the code without cap, and the tests failed on the missing name"
    )
    assert call.mutation


def test_a_name_another_hunk_goes_on_using_is_no_fix_of_its_own(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": f"from math import floor\n{AROUND}def whole(x):\n    return floor(x)\n",
            "tests/test_whole.py": "import refunds\n\n\ndef test_whole():\n"
            "    assert refunds.whole(1.5) == 1\n",
        },
        before={
            "refunds.py": f"import math\n{AROUND}def whole(x):\n    return math.floor(x) + 1\n"
        },
    )

    imports, fix = build(root).outcomes

    assert imports.reason.startswith("undoing it alone leaves the code without floor")
    assert fix.reason.startswith("undoing it alone leaves the code without math")


def test_a_name_whose_absence_was_the_bug_is_guarded(tmp_path):
    code = "import math\n" + AROUND + "def refund(amount, paid):\n    return math.floor(amount)\n"
    root = repo(
        tmp_path,
        {"refunds.py": code, "tests/test_refunds.py": TEST + CAPPED.replace("== 10", "== 15")},
        before={"refunds.py": code.replace("import math\n", "")},
    )

    assert len(build(root).mutations) == 1


def test_a_name_that_a_test_asks_for_itself_is_the_fix(tmp_path):
    asks = "\n\ndef test_cap():\n    import refunds\n\n    assert refunds.cap(15, 10) == 10\n"
    calls = "def refund(amount, paid):\n    return cap(amount, paid)\n"
    root = repo(
        tmp_path,
        {"refunds.py": CAP + AROUND + calls, "tests/test_refunds.py": TEST + CAPPED + asks},
        before={"refunds.py": AROUND + CODE},
    )

    assert len(build(root).mutations) == 2


def test_the_commits_tests_must_pass_with_the_fix(tmp_path):
    failing = "\n\ndef test_capped():\n    assert refund(15, 10) == 15\n"
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + failing})

    with pytest.raises(ChangeError, match="fails even with the fix in place"):
        build(root)
    assert git(root, "status", "--porcelain") == ""


def test_a_merge_commit_is_refused(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    fixed = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    git(root, "checkout", "-q", "-b", "side", "HEAD~1")
    commit(root, {"other.py": "x = 1\n"}, "other")
    git(root, "merge", "-q", "--no-edit", "--no-ff", "-m", "merge", fixed)

    with pytest.raises(ChangeError, match="is a merge of"):
        build(root)


def test_a_commit_without_a_test_is_refused(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED})

    with pytest.raises(ChangeError, match="changes no test file, so there is no test"):
        build(root)


def test_a_commit_that_adds_a_whole_file_is_reported(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "caps.py": "CAP = 10\n",
            "tests/test_refunds.py": TEST + CAPPED,
        },
    )

    result = build(root)

    added = [item for item in result.outcomes if item.file == "caps.py"]
    assert added and "added the whole file" in added[0].reason
    assert [m.file for m in result.mutations] == ["refunds.py"]


def test_out_never_replaces_a_file(tmp_path, capsys):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    out = tmp_path / "reviewed.txt"
    out.write_text("a spec someone reviewed\n", encoding="utf-8")

    assert (
        cli.main(["from-commit", "HEAD", "--root", str(root), "--cmd", CMD, "--out", str(out)]) == 2
    )

    assert "already exists" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "a spec someone reviewed\n"


def test_code_a_text_spec_cannot_hold_is_printed_as_json(tmp_path, capsys):
    marked = (
        "def refund(amount, paid):\n"
        "    if amount > paid:\n"
        '        """\n'
        "--- end\n"
        '        """\n'
        "        return paid\n"
        "    return amount\n"
    )
    root = repo(tmp_path, {"refunds.py": marked, "tests/test_refunds.py": TEST + CAPPED})

    assert cli.main(["from-commit", "HEAD", "--root", str(root), "--cmd", CMD]) == 0

    out = capsys.readouterr().out
    assert trial.needs_json(out)
    path = tmp_path / "printed.json"
    path.write_text(out, encoding="utf-8")
    (mutation,) = spec.load(path, root).mutations
    assert "\n--- end\n" in mutation.old


def test_a_spec_that_text_cannot_hold_is_written_as_json_beside_it(tmp_path, capsys):
    marked = FIXED.replace(
        "        return paid", '        """\n--- end\n        """\n        return paid'
    )
    root = repo(tmp_path, {"refunds.py": marked, "tests/test_refunds.py": TEST + CAPPED})
    (tmp_path / "guard.json").write_text("{}", encoding="utf-8")
    out = tmp_path / "guard.txt"

    assert (
        cli.main(["from-commit", "HEAD", "--root", str(root), "--cmd", CMD, "--out", str(out)]) == 0
    )

    assert not out.exists()
    assert (tmp_path / "guard.json").read_text(encoding="utf-8") == "{}"
    assert len(spec.load(tmp_path / "guard-2.json", root).mutations) == 1
    assert "guard-2.json; review the spec" in capsys.readouterr().err


def test_two_places_fixed_alike_that_are_one_now_are_undone_once(tmp_path):
    code = CODE.replace("    return", "    paid = abs(paid)\n    return")
    fixed = FIXED.replace("    if", "    paid = abs(paid)\n    if")
    between = "\n\n" + "x = 1\n" * 9 + "\n\n"
    root = repo(
        tmp_path,
        {
            "refunds.py": fixed + between + fixed.replace("refund(", "refund_all("),
            "tests/test_refunds.py": TEST + CAPPED,
        },
        before={"refunds.py": code + between + code.replace("refund(", "refund_all(")},
    )
    (root / "refunds.py").write_text(fixed, encoding="utf-8")

    result = build(root)

    assert [outcome.line for outcome in result.outcomes] == [3]
    assert "refunds.py, line 3: a second hunk of the same text" in result.skipped


def test_the_fixed_text_gets_lines_around_it_until_it_appears_once(tmp_path):
    credit = "\n\ndef credit(amount, paid):\n    return min(amount, paid)\n"
    root = repo(
        tmp_path,
        {
            "refunds.py": "def refund(amount, paid):\n    return min(amount, paid)\n" + credit,
            "tests/test_refunds.py": TEST + CAPPED,
        },
        before={"refunds.py": CODE + credit},
    )

    (mutation,) = build(root).mutations

    assert mutation.old == "def refund(amount, paid):\n    return min(amount, paid)"
    assert mutation.new == "def refund(amount, paid):\n    return amount"


def test_the_file_is_put_back_byte_for_byte(tmp_path):
    crlf = FIXED.replace("\n", "\r\n").encode()
    root = repo(
        tmp_path,
        {"refunds.py": crlf, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": CODE.replace("\n", "\r\n").encode()},
    )

    result = build(root)

    assert len(result.mutations) == 1
    assert (root / "refunds.py").read_bytes() == crlf


def test_a_command_that_may_keep_a_build_runs_again_on_the_restored_code(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    # A launcher named pytest, so the runner is known but it may build on the way; its third
    # run, the one after the restore, fails as a stale build would.
    tool = tmp_path / "bin" / "pytest"
    tool.parent.mkdir()
    runs = tmp_path / "runs"
    tool.write_text(
        "import pathlib, sys, pytest\n"
        f"runs = pathlib.Path({str(runs)!r})\n"
        "count = int(runs.read_text()) + 1 if runs.exists() else 1\n"
        "runs.write_text(str(count))\n"
        "args = ['-q', '-p', 'no:cacheprovider', *sys.argv[1:]]\n"
        "sys.exit(1 if count == 3 else pytest.main(args))\n",
        encoding="utf-8",
    )

    with pytest.raises(ChangeError, match="fails on the restored code"):
        build(root, (sys.executable, str(tool)))


def test_a_runner_it_cannot_point_at_single_tests_is_refused(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})

    with pytest.raises(ChangeError, match="runs none of those"):
        build(root, ("mvn", "test"))


def test_only_the_commits_own_tests_are_expected():
    output = (
        "  ● refund \u203a gives back part of a payment\n"
        "  ● refund \u203a never gives back more than was paid\n"
        "Tests: 2 failed, 2 total\n"
    )

    names = ["never gives back more than was paid"]
    assert trial.expected(runners.JEST, output, names) == (
        "● refund \u203a never gives back more than was paid",
    )
    assert len(trial.expected(runners.JEST, output, [])) == 2


def _change(path: str, before: str | None, after: str, lines: tuple[int, int]) -> Change:
    return Change(path, before, after, ranges=((lines[0], lines[0], *lines),))


GO_TEST = (
    'package billing\n\nimport "testing"\n\n'
    "func TestPart(t *testing.T) {\n}\n\n"
    "func TestCapped(t *testing.T) {\n\tif Refund(15, 10) != 10 {\n\t\tt.Fatal()\n\t}\n}\n"
)


def test_go_tests_run_by_package_and_name(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/shop\n", encoding="utf-8")
    _write(tmp_path, "billing/refunds_test.go", GO_TEST)
    change = _change("billing/refunds_test.go", GO_TEST[:60], GO_TEST, (7, 12))

    chosen = from_commit._tests(tmp_path, [change], None)

    assert chosen.cmd == ("go", "test", "./billing", "-run", "^(TestCapped)$")
    assert chosen.cwd == ""


RUST = "pub fn refund(amount: u32, paid: u32) -> u32 {\n    amount\n}\n"
RUST_FIXED = RUST.replace("    amount\n", "    amount.min(paid)\n")
RUST_TESTS = (
    "\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n"
    "    #[test]\n    fn part() {\n        assert_eq!(refund(5, 10), 5);\n    }\n"
)
RUST_CAPPED = "\n    #[test]\n    fn capped() {\n        assert_eq!(refund(15, 10), 10);\n    }\n"
CRATE = {"Cargo.toml": '[package]\nname = "shop"\n'}


def _cargo(monkeypatch, *failing: str, passed: int = 1) -> list[tuple[str, ...]]:
    """Have cargo test fail [failing] wherever the fix is undone; returns the commands it ran."""
    ran = []

    def go(cmd, cwd, **kept):
        ran.append(tuple(cmd))
        broken = "min(paid)" not in (pathlib.Path(cwd) / "src/lib.rs").read_text(encoding="utf-8")
        lines = [f"test {name} ... FAILED" for name in failing] if broken else []
        result = "FAILED. 0" if lines else f"ok. {passed}"
        output = "\n".join([*lines, f"test result: {result} passed; 0 failed", ""])
        return process.Outcome(101 if lines else 0, output, 0.1)

    monkeypatch.setattr(process, "run", go)
    return ran


def test_a_rust_fix_is_undone_with_the_tests_in_its_own_file_left_alone(tmp_path, monkeypatch):
    root = repo(
        tmp_path,
        {"src/lib.rs": RUST_FIXED + RUST_TESTS + RUST_CAPPED + "}\n"},
        before={**CRATE, "src/lib.rs": RUST + RUST_TESTS + "}\n"},
    )
    _cargo(monkeypatch, "tests::capped")

    result = from_commit.build(root, "HEAD")

    (mutation,) = result.mutations
    assert len(result.outcomes) == 1
    assert (mutation.old, mutation.new) == ("    amount.min(paid)", "    amount")
    assert mutation.cmd == ("cargo", "test", "--lib", "--", "tests::capped")
    assert mutation.expect == ("test tests::capped ... FAILED",)


def test_a_rust_commit_of_tests_alone_changes_no_code(tmp_path):
    root = repo(
        tmp_path,
        {"src/lib.rs": RUST_FIXED + RUST_TESTS + RUST_CAPPED + "}\n"},
        before={**CRATE, "src/lib.rs": RUST_FIXED + RUST_TESTS + "}\n"},
    )

    with pytest.raises(ChangeError, match="changes no code"):
        from_commit.build(root, "HEAD")


def test_a_rust_file_whose_tests_alone_changed_is_said_beside_the_fix(tmp_path, monkeypatch):
    paid = "pub fn paid() {}\n" + RUST_TESTS
    root = repo(
        tmp_path,
        {"src/lib.rs": RUST_FIXED, "src/paid.rs": paid + RUST_CAPPED + "}\n"},
        before={**CRATE, "src/lib.rs": RUST, "src/paid.rs": paid + "}\n"},
    )
    _cargo(monkeypatch, "paid::tests::capped")

    result = from_commit.build(root, "HEAD")

    assert [item.file for item in result.outcomes] == ["src/lib.rs"]
    assert "src/paid.rs: only its tests changed" in result.skipped


def test_a_rust_test_program_runs_by_its_name_in_its_crate(tmp_path):
    _write(tmp_path, "till/Cargo.toml", CRATE["Cargo.toml"])
    after = "#[test]\nfn part() {}\n\n#[test]\nfn capped() {}\n"
    _write(tmp_path, "till/tests/refunds.rs", after)
    change = _change("till/tests/refunds.rs", after[:22], after, (3, 5))

    chosen = from_commit._tests(tmp_path, [change], None)

    assert chosen.cmd == ("cargo", "test", "--test=refunds", "--", "capped")
    assert chosen.cwd == "till"


def test_a_table_beside_the_tests_of_a_rust_module_runs_the_module(tmp_path):
    _write(tmp_path, "Cargo.toml", CRATE["Cargo.toml"])
    _write(tmp_path, "src/lib.rs", "mod refunds;\n")
    after = RUST + "\n#[cfg(test)]\nconst CASES: [u32; 1] = [15];\n" + RUST_TESTS + "}\n"
    _write(tmp_path, "src/refunds.rs", after)

    chosen = from_commit._tests(tmp_path, [_change("src/refunds.rs", RUST, after, (4, 6))], None)

    assert chosen.cmd == ("cargo", "test", "--lib", "--", "refunds")
    assert chosen.names == ("refunds",)


def test_a_cargo_command_that_runs_no_test_is_refused(tmp_path, monkeypatch):
    root = repo(
        tmp_path,
        {"src/lib.rs": RUST_FIXED + RUST_TESTS + RUST_CAPPED + "}\n"},
        before={**CRATE, "src/lib.rs": RUST + RUST_TESTS + "}\n"},
    )
    _cargo(monkeypatch, passed=0)

    with pytest.raises(ChangeError, match="runs no test"):
        from_commit.build(root, "HEAD")


def test_a_rust_test_is_the_commits_by_its_path_its_module_or_its_cases():
    output = "".join(
        f"test {path} ... FAILED\n"
        for path in ("caps::part", "tests::caps", "tests::caps::case_1", "tests::caps_all")
    )

    assert trial.expected(runners.CARGO, output, ["tests::caps"]) == (
        "test tests::caps ... FAILED",
        "test tests::caps::case_1 ... FAILED",
    )


DART_TEST = (
    "import 'package:test/test.dart';\n\nvoid main() {\n  group('refund', () {\n"
    "    test('part', () {});\n    test('never more than paid', () {});\n  });\n}\n"
)


@pytest.mark.parametrize(
    ("needs", "program"),
    [
        ("dev_dependencies:\n  test: ^1.25.0\n", "dart"),
        ("  flutter:\n    sdk: flutter\n", "flutter"),
    ],
)
def test_dart_tests_run_by_file_with_the_program_of_their_package(tmp_path, needs, program):
    _write(tmp_path, "till/pubspec.yaml", f"name: till\ndependencies:\n{needs}")
    _write(tmp_path, "till/test/refund_test.dart", DART_TEST)
    change = _change("till/test/refund_test.dart", DART_TEST[:9], DART_TEST, (5, 6))
    helper = _change("till/test/helper.dart", None, "void help() {}\n", (0, 1))

    chosen = from_commit._tests(tmp_path, [change, helper], None)

    assert chosen.cmd == (program, "test", "-r", "expanded", "test/refund_test.dart")
    assert chosen.cwd == "till"
    assert chosen.names == ("refund never more than paid",)


@pytest.mark.parametrize("runner", [runners.DART, runners.FLUTTER])
def test_a_dart_test_is_the_commits_by_the_end_of_the_name_printed(runner):
    output = (
        "00:01 +0 -1: test/refund_test.dart: refund caps [E]\n"
        "00:01 +0 -2: test/refund_test.dart: refund recaps [E]\n"
        "00:01 +0 -3: test/refund_test.dart: refund caps (variant: web) [E]\n"
        "00:01 +0 -4: test/refund_test.dart: refund caps the payment [E]\n"
        "00:01 +0 -5: test/refund_test.dart: refund caps (variant: Size(8.0, 6.0)) [E]\n"
    )

    assert trial.expected(runner, output, ["caps"]) == (
        "refund caps (variant: Size(8.0, 6.0)) [E]",
        "refund caps (variant: web) [E]",
        "refund caps [E]",
    )


def test_jest_is_chosen_from_the_package_and_runs_the_test_file(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(
        json.dumps({"devDependencies": {"jest": "^30.0.0"}}), encoding="utf-8"
    )
    after = 'test("part", () => {});\n\ntest("never more than paid", () => {\n  x();\n});\n'
    _write(tmp_path, "web/src/refunds.test.js", after)
    change = _change("web/src/refunds.test.js", after[:24], after, (2, 5))

    chosen = from_commit._tests(tmp_path, [change], None)

    assert chosen.cmd == ("npx", "jest", "src/refunds.test.js")
    assert chosen.cwd == "web"
    assert chosen.names == ("never more than paid",)


def _write(root: pathlib.Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def test_a_table_beside_the_tests_makes_any_failure_in_the_file_count(tmp_path):
    after = (
        "test('falsy', () => {});\n\nconst cases = {\n  'foo/': 'foo',\n};\n"
        "for (const input in cases) test(input, () => check(input));\n"
    )
    _write(tmp_path, "refunds.test.js", after)
    named = "test('caps', () => {\n  caps();\n});\n"
    _write(tmp_path, "caps.test.js", named)
    changes = [
        _change("refunds.test.js", "before", after, (3, 4)),
        _change("caps.test.js", "before", named, (1, 2)),
    ]

    chosen = from_commit._tests(tmp_path, changes, ("npx", "vitest", "run"))

    assert chosen.cmd == ("npx", "vitest", "run", "refunds.test.js", "caps.test.js")
    assert chosen.names == ()


def test_a_test_renamed_since_is_left_out_and_said(tmp_path):
    more = CAPPED + CAPPED.replace("capped", "capped_twice")
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + more})
    path = root / "tests/test_refunds.py"
    path.write_text(path.read_text().replace("test_capped_twice", "test_cap"), encoding="utf-8")

    result = build(root)

    (mutation,) = result.mutations
    assert mutation.cmd[len(PYTEST) :] == ("tests/test_refunds.py::test_capped",)
    assert (
        "tests/test_refunds.py, test_capped_twice: a test that is not there any more"
        in result.skipped
    )


def test_tests_that_are_all_renamed_since_are_refused(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    (root / "tests/test_refunds.py").write_text(TEST, encoding="utf-8")

    with pytest.raises(
        ChangeError,
        match=r"none of the tests the commit changed is there any more: "
        r"tests/test_refunds\.py, test_capped$",
    ):
        build(root)


def test_a_go_test_moved_within_its_package_is_still_there(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/shop\n", encoding="utf-8")
    _write(tmp_path, "billing/refunds_test.go", "package billing\n")
    _write(tmp_path, "billing/caps_test.go", GO_TEST)
    change = _change("billing/refunds_test.go", GO_TEST[:60], GO_TEST, (7, 12))

    assert from_commit._tests(tmp_path, [change], None).names == ("TestCapped",)


def test_test_files_gone_since_are_named(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    (root / "tests/test_refunds.py").unlink()

    with pytest.raises(
        ChangeError, match=r"none of the test files .* is there any more: tests/test_refunds\.py"
    ):
        build(root)


def test_a_test_file_gone_since_is_left_out_and_said(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "tests/test_refunds.py": TEST + CAPPED,
            "tests/test_old.py": "def test_old():\n    pass\n",
        },
    )
    (root / "tests/test_old.py").unlink()

    result = build(root)

    assert len(result.mutations) == 1
    assert "tests/test_old.py: a test file that is not there any more" in result.skipped


def test_what_sets_the_project_up_is_not_undone(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "tests/test_refunds.py": TEST + CAPPED,
            "pyproject.toml": "[project]\nversion = '2'\n",
        },
        before={"pyproject.toml": "[project]\nversion = '1'\n"},
    )

    result = build(root)

    assert [item.file for item in result.outcomes] == ["refunds.py"]
    assert "pyproject.toml: it sets the project up" in result.skipped


def test_a_failure_in_another_test_is_named(tmp_path, monkeypatch):
    failing = "FAIL  a.test.js > refund > part"
    verdict = run.Verdict(run.CAUGHT, "undo", failing, (failing,))
    monkeypatch.setattr(
        trial,
        "attempt",
        lambda mutation, root, **kept: trial.Trial(mutation, verdict, "a.test.js > refund > part"),
    )
    tests = from_commit._Tests(runners.VITEST, ("npx", "vitest", "run"), "", ("caps",))

    outcome = from_commit._try(
        tmp_path, from_commit.Hunk("a.js", 1, "a", "b"), tests, "966f50a", None
    )

    assert outcome.reason == (
        "the run failed, only in tests the commit did not change: a.test.js > refund > part"
    )


def test_an_undone_hunk_that_hangs_is_stopped_soon(tmp_path, monkeypatch):
    slept = "import time\n\n\ndef refund(amount, paid):\n    time.sleep(60)\n"
    root = repo(
        tmp_path,
        {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": slept},
    )
    monkeypatch.setattr(from_commit, "_HANG_FLOOR", 1.0)
    monkeypatch.setattr(run, "HANG_FACTOR", 1)

    (outcome,) = build(root).outcomes

    assert outcome.reason.startswith("still running after")


def test_a_go_command_that_runs_no_test_is_refused(tmp_path, monkeypatch):
    root = repo(
        tmp_path,
        {"refunds.go": "package shop // capped\n", "refunds_test.go": GO_TEST},
        before={"refunds.go": "package shop\n", "go.mod": "module example.com/shop\n"},
    )
    said = "ok  \texample.com/shop\t0.002s"
    outputs = [f"{said} [no tests to run]\n", f"{said}\n"]
    monkeypatch.setattr(
        process, "run", lambda *args, **kept: process.Outcome(0, outputs.pop(0), 0.1)
    )

    with pytest.raises(ChangeError, match="runs no test"):
        from_commit.build(root, "HEAD")


def test_a_node_test_file_may_have_any_name_when_it_declares_a_test(tmp_path):
    texts = {"test/refunds.js": "test('caps', () => {});\n", "test/helper.js": "export {};\n"}
    for path, text in texts.items():
        _write(tmp_path, path, text)

    changes = [_change(path, None, text, (0, 1)) for path, text in texts.items()]

    assert from_commit._tests(tmp_path, changes, None).cmd == ("node", "--test", "test/refunds.js")


def test_a_failing_test_is_the_commits_only_by_its_whole_name():
    jest = "  ● refund \u203a caps\n  ● refund \u203a caps the payment\n"
    vitest = (
        " FAIL  src/refunds.test.js > refund > caps\n"
        " FAIL  src/refunds.test.js > refund > caps the payment\n"
    )
    node = "not ok 1 - caps\nnot ok 2 - caps the payment\n✖ caps (1.234ms)\n"

    assert trial.expected(runners.JEST, jest, ["caps"]) == ("● refund \u203a caps",)
    assert trial.expected(runners.VITEST, vitest, ["caps"]) == (
        "FAIL  src/refunds.test.js > refund > caps",
    )
    assert trial.expected(runners.NODE, node, ["caps"]) == ("caps", "not ok", "✖")


def test_a_title_that_holds_what_a_runner_joins_names_with_is_still_found():
    jest = "  ● refund \u203a a \u203a b\n"
    vitest = " FAIL  a.test.js > refund > paid > owed\n"
    node = "not ok 1 - caps \\#12\n"

    assert trial.expected(runners.JEST, jest, ["a \u203a b"]) == ("● refund \u203a a \u203a b",)
    assert trial.expected(runners.VITEST, vitest, ["paid > owed"]) == (vitest.strip(),)
    assert trial.expected(runners.NODE, node, ["caps #12"]) == ("caps \\#12", "not ok")


def test_a_commit_that_changes_no_code_is_refused(tmp_path):
    whole = "\n\ndef test_whole():\n    assert refund(5, 5) == 5\n"
    root = repo(tmp_path, {"tests/test_refunds.py": TEST + whole})

    with pytest.raises(ChangeError, match="changes no code"):
        build(root)


def test_a_name_that_is_no_commit_is_refused(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})

    with pytest.raises(ChangeError, match="is not a commit"):
        from_commit.build(root, "no-such-commit", prefix=PYTEST)


def test_the_first_commit_is_refused(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    commit(root, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED}, "refunds")

    with pytest.raises(ChangeError, match="has no parent"):
        build(root)


def test_tests_for_two_runners_need_cmd_to_choose(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "tests/test_refunds.py": TEST + CAPPED,
            "web/refunds.test.js": 'test("caps", () => {});\n',
        },
    )

    with pytest.raises(ChangeError, match="more than one runner"):
        from_commit.build(root, "HEAD", prefix=None)


def test_tests_in_two_projects_are_refused(tmp_path):
    jest = json.dumps({"devDependencies": {"jest": "^30.0.0"}})
    changes = []
    for folder in ("web", "admin"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "package.json").write_text(jest, encoding="utf-8")
        changes.append(_change(f"{folder}/refunds.test.js", None, 'test("caps");\n', (0, 1)))

    with pytest.raises(ChangeError, match="2 different projects"):
        from_commit._tests(tmp_path, changes, None)


def test_test_files_no_runner_runs_are_refused(tmp_path):
    change = _change("tests/RefundsTest.java", None, "class RefundsTest {}\n", (0, 1))

    with pytest.raises(ChangeError, match=r"none of those runs tests/RefundsTest\.java"):
        from_commit._tests(tmp_path, [change], None)


def test_test_files_that_hold_no_tests_are_refused(tmp_path):
    change = _change("tests/conftest.py", None, "import refunds\n", (0, 1))

    with pytest.raises(ChangeError, match="no test file that pytest runs"):
        from_commit._tests(tmp_path, [change], None)


def test_a_file_deleted_since_is_reported(tmp_path):
    root = repo(
        tmp_path,
        {"refunds.py": FIXED, "notes.py": "NOTE = 2\n", "tests/test_refunds.py": TEST + CAPPED},
        before={"notes.py": "NOTE = 1\n"},
    )
    commit(root, {"notes.py": None}, "notes: gone")

    result = from_commit.build(root, "HEAD~1", prefix=PYTEST)

    gone = [item for item in result.outcomes if item.file == "notes.py"]
    assert gone and gone[0].reason == "the file is no longer there"
    assert [m.file for m in result.mutations] == ["refunds.py"]


def test_a_fix_rewritten_since_is_reported(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    shorter = "def refund(amount, paid):\n    return min(amount, paid)\n"
    commit(root, {"refunds.py": shorter}, "refunds: shorter")

    result = from_commit.build(root, "HEAD~1", prefix=PYTEST)

    assert not result.mutations
    assert result.outcomes[0].reason == "the fixed text is not in the file any more"


def test_a_fix_found_twice_even_with_its_surroundings_is_reported(tmp_path):
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    commit(root, {"refunds.py": FIXED + "\n\n" + FIXED}, "refunds: twice")

    result = from_commit.build(root, "HEAD~1", prefix=PYTEST)

    assert not result.mutations
    assert result.outcomes[0].reason == (
        "the fixed text appears 2 times, even with the lines around it"
    )


def test_a_fix_whose_surroundings_changed_is_reported(tmp_path):
    whole = FIXED.replace("    return amount\n", "    return int(amount)\n")
    root = repo(tmp_path, {"refunds.py": FIXED, "tests/test_refunds.py": TEST + CAPPED})
    commit(root, {"refunds.py": whole + "\n\n" + whole}, "refunds: twice, in whole numbers")

    result = from_commit.build(root, "HEAD~1", prefix=PYTEST)

    assert not result.mutations
    assert result.outcomes[0].reason == "the code around the fix has changed since the commit"


def test_a_file_that_is_not_utf8_is_left_alone(tmp_path):
    root = repo(
        tmp_path,
        {
            "refunds.py": FIXED,
            "names.py": b"CAFE = 'caf\xe9!'\n",
            "tests/test_refunds.py": TEST + CAPPED,
        },
        before={"names.py": b"CAFE = 'caf\xe9'\n"},
    )

    result = build(root)

    assert "names.py: not UTF-8 text" in result.skipped
    assert [m.file for m in result.mutations] == ["refunds.py"]


def test_changes_a_few_lines_apart_are_one_hunk(tmp_path):
    before = "def refund(amount, paid):\n    given = amount\n    fee = 0\n    return given - fee\n"
    after = (
        "def refund(amount, paid):\n"
        "    given = min(amount, paid)\n"
        "    fee = 0\n"
        "    return given + fee\n"
    )
    root = repo(
        tmp_path,
        {"refunds.py": after, "tests/test_refunds.py": TEST + CAPPED},
        before={"refunds.py": before},
    )

    (outcome,) = build(root).outcomes

    assert outcome.mutation is not None
    assert outcome.mutation.old == (
        "    given = min(amount, paid)\n    fee = 0\n    return given + fee"
    )
