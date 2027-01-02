"""Checking that specs still fit the code, without running anything."""

from __future__ import annotations

import pathlib

import pytest

from seeitfail import check, cli, runners

from support import GUARD, guarded, mutation, python, write_spec


def test_check_finds_a_stale_anchor_and_runs_nothing(tmp_path):
    root = guarded(tmp_path)
    ran = python("import pathlib; pathlib.Path('ran.txt').write_text('ran')")
    fresh = mutation("fresh", "limit = 3", "limit = 4", cmd=ran)
    stale = mutation("stale", "limit = 9", "limit = 4", cmd=ran)
    path = root / "spec.json"

    write_spec(path, fresh)
    assert cli.main(["check", str(path), "--root", str(root)]) == 0

    write_spec(path, fresh, stale)
    assert cli.main(["check", str(path), "--root", str(root)]) == 1
    assert not (root / "ran.txt").exists()
    assert (root / "guard.txt").read_text() == GUARD


def test_a_missing_file_is_stale(tmp_path):
    assert check.problems(mutation(file="gone.txt"), tmp_path) == ["file not found: gone.txt"]


def test_a_missing_or_non_folder_cwd_is_stale(tmp_path):
    (tmp_path / "code.txt").write_text("old", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    assert (
        check.problems(mutation(file="code.txt", old="old", new="new", cwd="backend"), tmp_path)
        == []
    )
    assert (
        check.problems(mutation(file="code.txt", old="old", new="new", cwd="missing"), tmp_path)
        == ["no folder missing"]
    )
    (tmp_path / "not_a_folder").write_text("hi", encoding="utf-8")
    assert check.problems(
        mutation(file="code.txt", old="old", new="new", cwd="not_a_folder"), tmp_path
    ) == ["no folder not_a_folder"]


def _flutter(*expect: str):
    return mutation(
        "x",
        "a",
        "b",
        file="t_test.dart",
        cmd=("flutter", "test", "--no-pub", "t_test.dart"),
        expect=expect,
    )


def test_a_flutter_mutation_naming_a_renamed_test_is_stale(tmp_path):
    # flutter prints a test's groups before its name, so the end of a name
    # still names it.
    (tmp_path / "t_test.dart").write_text(
        "part 't_test.more.dart';\n"
        "void main() {\n"
        "  group('a group', () {\n"
        "    test('a test as it is '\n"
        "        'called now', () {});\n"
        "  });\n"
        "  _more();\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "t_test.more.dart").write_text(
        "part of 't_test.dart';\nvoid _more() => testWidgets('one in a part', (t) async {});\n",
        encoding="utf-8",
    )
    for current in (
        "a group a test as it is called now [E]",
        "called now [E]",
        "one in a part [E]",
    ):
        assert runners.dart_stale_names(_flutter(current), tmp_path) == [], current
    assert runners.dart_stale_names(_flutter("a test as it was called [E]"), tmp_path) == [
        'no test is named "a test as it was called"'
    ]
    # A name without " [E]" is not a failure to look for; a missing file is stale.
    assert runners.dart_stale_names(_flutter("a test as it was called"), tmp_path) == []
    (tmp_path / "t_test.dart").unlink()
    assert runners.dart_stale_names(_flutter("called now [E]"), tmp_path) == [
        "no test file t_test.dart"
    ]


def test_the_variant_flutter_prints_after_a_name_is_not_part_of_it(tmp_path):
    # testWidgets(..., variant: ...) runs once for each value, and flutter
    # prints the value after the name: it is nowhere in the test file.
    (tmp_path / "t_test.dart").write_text(
        "void main() {\n"
        "  testWidgets('it closes', (t) async {},\n"
        "      variant: TargetPlatformVariant.only(TargetPlatform.windows));\n"
        "  testWidgets('it fits', (t) async {}, variant: sizes);\n"
        "  test('it is the last (variant: b)', () {});\n"
        "}\n",
        encoding="utf-8",
    )
    for current in (
        "it closes (variant: TargetPlatform.windows) [E]",
        "closes (variant: TargetPlatform.windows) [E]",
        "a group it fits (variant: Size(800.0, 600.0)) [E]",
        "it is the last (variant: b) [E]",
    ):
        assert runners.dart_stale_names(_flutter(current), tmp_path) == [], current
    # A renamed test is still found, and named as the spec has it.
    assert runners.dart_stale_names(
        _flutter("it shuts (variant: TargetPlatform.windows) [E]"), tmp_path
    ) == ['no test is named "it shuts (variant: TargetPlatform.windows)"']


def test_a_name_built_at_run_time_is_not_called_missing(tmp_path):
    # test(c['name'], ...) takes its names from data, so a name missing from
    # the literals proves nothing.
    (tmp_path / "t_test.dart").write_text(
        "void main() {\n"
        "  test('a literal name', () {});\n"
        "  for (final c in cases) {\n"
        "    test(c['name'] as String, () {});\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    assert runners.dart_stale_names(_flutter("a case from the data [E]"), tmp_path) == []


def test_a_flutter_or_dart_mutation_that_names_no_failure_is_weak():
    # flutter test, and dart test with its expanded reporter, print every test's
    # name as it starts, so an expected name without " [E]" can be shown by a
    # test that passes.
    assert runners.weak_expects(_flutter("a test [E]")) == []
    assert runners.weak_expects(_flutter("a test [E]", "Expected: <3>")) == []
    assert runners.weak_expects(_flutter("a test"))
    assert runners.weak_expects(_flutter())
    dart = mutation(cmd="dart test test/x_test.dart", expect=("a test",))
    assert runners.weak_expects(dart)
    pytest_run = mutation(cmd="pytest -q", expect=("FAILED tests/test_x.py::test_y",))
    assert runners.weak_expects(pytest_run) == []


def test_check_finds_a_flutter_mutation_that_names_no_failure(tmp_path):
    root = guarded(tmp_path)
    (root / "t_test.dart").write_text("void main() {\n  test('a test', () {});\n}\n")
    path = root / "spec.json"
    for expect, status in ((("a test [E]",), 0), (("a test",), 1), ((), 1)):
        flutter = mutation(cmd=("flutter", "test", "--no-pub", "t_test.dart"), expect=expect)
        write_spec(path, flutter)
        assert cli.main(["check", str(path), "--root", str(root)]) == status, expect


def _go_package(root: pathlib.Path) -> None:
    (root / "pkg").mkdir()
    (root / "pkg" / "x_test.go").write_text("package pkg\n\nfunc TestNow(t *testing.T) {}\n")


def _go(*expect: str, run: str | None = "^TestNow$"):
    cmd = ("go", "test", "-count=1", *(("-run", run) if run is not None else ()), "./pkg/")
    return mutation("x", "a", "b", file="x.go", cmd=cmd, expect=expect)


def test_go_patterns_starting_with_a_dot_are_not_packages(tmp_path):
    _go_package(tmp_path)
    for flag in ("-run", "-skip", "-bench", "-fuzz", "-list"):
        cmd = ("go", "test", flag, ".*Now$", "./pkg")
        assert runners.go_stale_names(mutation(cmd=cmd), tmp_path) == [], flag
    assert runners.go_stale_names(mutation(cmd="go test -run=.* ./pkg"), tmp_path) == []
    assert runners.go_stale_names(_go(run=".*Gone$"), tmp_path) == [
        "-run .*Gone$ matches no test, so nothing would run"
    ]
    missing = mutation(cmd=("go", "test", "-run", ".*", "./missing"))
    assert runners.go_stale_names(missing, tmp_path) == ["no package missing"]


@pytest.mark.parametrize(
    "cmd",
    [
        "go test --run .*Now ./pkg",
        "go test -coverprofile ./cover.out ./pkg",
        "go test -o ./bin/pkg.test ./pkg",
        "go test -exec ./wrapper ./pkg",
        "go test ./pkg -args ./data",
        "go test -args ./data",
        "go test ./pkg -update ./golden",
    ],
)
def test_what_a_go_flag_takes_is_not_a_package(tmp_path, cmd):
    _go_package(tmp_path)
    assert runners.go_stale_names(mutation(cmd=cmd), tmp_path) == []
    gone = mutation(cmd=cmd, expect=("--- FAIL: TestThen",))
    assert runners.go_stale_names(gone, tmp_path) == ['no test is named "TestThen"']


@pytest.mark.parametrize("cmd", ["go test -C ./pkg ./...", "go -C ./pkg test ./..."])
def test_go_test_reads_its_packages_from_the_folder_it_changes_to(tmp_path, cmd):
    _go_package(tmp_path)
    (tmp_path / "x_test.go").write_text("package x\n\nfunc TestThen(t *testing.T) {}\n")
    assert runners.go_stale_names(mutation(cmd=cmd), tmp_path) == []
    gone = mutation(cmd=cmd, expect=("--- FAIL: TestThen",))
    assert runners.go_stale_names(gone, tmp_path) == ['no test is named "TestThen"']


def test_a_go_mutation_naming_a_renamed_test_is_stale(tmp_path):
    # A -run pattern that matches no test runs nothing, and go test answers
    # "ok"; an expected "--- FAIL:" naming a test that is gone is never met.
    _go_package(tmp_path)
    assert runners.go_stale_names(_go("--- FAIL: TestNow"), tmp_path) == []
    assert runners.go_stale_names(_go("--- FAIL: TestNow/a_case (0.01s)"), tmp_path) == []
    assert runners.go_stale_names(_go("--- FAIL: TestNow", run="^TestThen$"), tmp_path) == [
        "-run ^TestThen$ matches no test, so nothing would run"
    ]
    assert runners.go_stale_names(_go("--- FAIL: TestThen", run=None), tmp_path) == [
        'no test is named "TestThen"'
    ]
    assert runners.go_stale_names(mutation(cmd="pytest -q"), tmp_path) == []


def test_a_pytest_path_with_a_space_is_still_checked(tmp_path):
    # pytest prints the path it was given: a file whose name holds a space, or
    # an absolute path, must still be read, or the check quietly stops existing.
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test limits.py").write_text("def test_limit():\n    pass\n", encoding="utf-8")
    stale = _pytest("FAILED tests/test limits.py::test_limit_gone")
    assert runners.pytest_stale_names(stale, tmp_path) == [
        'no test or class is named "test_limit_gone" in tests/test limits.py'
    ]
    fresh = _pytest("FAILED tests/test limits.py::test_limit")
    assert runners.pytest_stale_names(fresh, tmp_path) == []
    windows = _pytest("FAILED C:\\repo\\tests\\test_limits.py::test_limit")
    assert runners.pytest_stale_names(windows, tmp_path) == [
        "no test file C:\\repo\\tests\\test_limits.py"
    ]


def test_a_pytest_id_ends_at_its_file(tmp_path):
    # An expect may keep pytest's message after the file. The file ends at the
    # first .py that "::", a space or the end follows, not at a later one.
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_limits.py").write_text("def test_limit():\n    pass\n", encoding="utf-8")
    error = _pytest("ERROR tests/test_limits.py - see conftest.py")
    assert runners.pytest_stale_names(error, tmp_path) == []
    spaced = _pytest("FAILED tests/test_limits.py::test_limit - assert 'a.py' in names")
    assert runners.pytest_stale_names(spaced, tmp_path) == []


def test_a_test_file_edited_between_checks_is_read_again(tmp_path):
    # Each version of a test file is read once; an edit makes a new version.
    _go_package(tmp_path)
    assert runners.go_stale_names(_go("--- FAIL: TestNow", run=None), tmp_path) == []
    (tmp_path / "pkg" / "x_test.go").write_text("package pkg\n\nfunc TestLater(t *testing.T) {}\n")
    assert runners.go_stale_names(_go("--- FAIL: TestNow", run=None), tmp_path) == [
        'no test is named "TestNow"'
    ]
    tests = tmp_path / "tests"
    tests.mkdir()
    source = tests / "test_limits.py"
    source.write_text("def test_limit():\n    pass\n", encoding="utf-8")
    expected = _pytest("FAILED tests/test_limits.py::test_limit")
    assert runners.pytest_stale_names(expected, tmp_path) == []
    source.write_text("def test_renamed_limit():\n    pass\n", encoding="utf-8")
    assert runners.pytest_stale_names(expected, tmp_path) == [
        'no test or class is named "test_limit" in tests/test_limits.py'
    ]


def test_check_finds_a_go_mutation_that_runs_no_test(tmp_path):
    root = guarded(tmp_path)
    _go_package(root)
    path = root / "spec.json"
    for pattern, status in (("^TestNow$", 0), ("^TestThen$", 1)):
        go = mutation(cmd=("go", "test", "-run", pattern, "./pkg/"), expect=("--- FAIL: TestNow",))
        write_spec(path, go)
        assert cli.main(["check", str(path), "--root", str(root)]) == status, pattern


def _junit_project(root: pathlib.Path) -> pathlib.Path:
    java = root / "shop/src/test/java/payments/RefundTest.java"
    java.parent.mkdir(parents=True)
    java.write_text(
        "package payments;\n"
        "public class RefundTest {\n"
        "    char quote = '\"';\n"
        '    @Test\n    public void needsApproval() { String message = "approved"; }\n'
        "    // @Test void removed() {}\n"
        "    void helper() {}\n"
        "}\n",
        encoding="utf-8",
    )
    kotlin = root / "shop/other/src/test/kotlin/MoreTests.kt"
    kotlin.parent.mkdir(parents=True)
    kotlin.write_text(
        "class PaymentTest {\n    @Test fun removed() {}\n    @Test fun `needs approval`() {}\n}\n",
        encoding="utf-8",
    )
    return java


def test_check_finds_a_gradle_test_missing_from_its_class(tmp_path):
    root = guarded(tmp_path)
    _junit_project(root)
    gradle = mutation(
        cmd=("./gradlew", "test", "--tests", "RefundTest"),
        cwd="shop",
        expect=("RefundTest > needsApproval()", "RefundTest > removed", "RefundTest > helper"),
    )
    assert check.problems(gradle, root) == [
        'no test is named "removed" in RefundTest',
        'no test is named "helper" in RefundTest',
    ]
    spec = write_spec(root / "spec.json", gradle)
    assert cli.main(["check", str(spec), "--root", str(root)]) == 1


def test_maven_checks_the_selected_class_or_all_test_classes(tmp_path):
    _junit_project(tmp_path)
    expected = ("needsApproval", "removed", "wasDeleted()")
    selected = mutation(cmd="cd shop && ./mvnw test -Dtest=RefundTest", expect=expected)
    assert runners.junit_stale_names(selected, tmp_path) == [
        'no test is named "removed" in RefundTest',
        'no test is named "wasDeleted" in RefundTest',
    ]
    all_tests = mutation(cmd="mvn test", expect=expected)
    assert runners.junit_stale_names(all_tests, tmp_path) == ['no test is named "wasDeleted"']


def test_junit_reads_kotlin_names_and_skips_ambiguous_cases(tmp_path):
    java = _junit_project(tmp_path)
    for cmd, expected in (
        ("gradle test", ("PaymentTest > needs approval()", "RefundTest > nested > test")),
        ("mvn test -Dtest=PaymentTest", ("needs approval()", "expected: 3, actual: 2")),
        ("mvn test", ("some assertion failed",)),
        ("mvn test -Dtest=Refund*", ("unknown",)),
        ("pytest", ("unknown",)),
    ):
        assert runners.junit_stale_names(mutation(cmd=cmd, expect=expected), tmp_path) == []
    gone = mutation(cmd="gradle test", expect=("PaymentTest > paid in full()",))
    assert runners.junit_stale_names(gone, tmp_path) == [
        'no test is named "paid in full" in PaymentTest'
    ]
    unknown = mutation(cmd="mvn test -Dtest=RefundTest", expect=("unknown",))
    for source in (
        "class RefundTest extends BaseTest {}",
        'class RefundTest { @DisplayName("unknown") @Test void a() {} }',
        "class RefundTest { @ParameterizedTest void unknown(int i) {} }",
    ):
        java.write_text(source, encoding="utf-8")
        assert runners.junit_stale_names(unknown, tmp_path) == []


def test_junit_reads_kotlin_beside_java_and_skips_what_it_cannot_see(tmp_path):
    # Android keeps Kotlin tests under src/test/java.  A class found in no Java or Kotlin test may
    # be an instrumented, Groovy or Scala one, so it is skipped rather than reported.
    _junit_project(tmp_path)
    android = tmp_path / "shop/src/test/java/payments/AndroidTest.kt"
    android.write_text("class AndroidTest {\n    @Test fun works() {}\n}\n", encoding="utf-8")
    gradle = mutation(
        cmd="gradle test",
        cwd="shop",
        expect=("AndroidTest > works", "AndroidTest > gone", "RefundSpec > anything"),
    )
    assert runners.junit_stale_names(gradle, tmp_path) == ['no test is named "gone" in AndroidTest']
    bare = mutation(cmd="mvn test", expect=("wasDeleted()",))
    assert runners.junit_stale_names(bare, tmp_path) == ['no test is named "wasDeleted"']
    spock = tmp_path / "shop/src/test/groovy/RefundSpec.groovy"
    spock.parent.mkdir(parents=True)
    spock.write_text("class RefundSpec {}\n", encoding="utf-8")
    assert runners.junit_stale_names(bare, tmp_path) == []


def _cargo(*expect: str):
    return mutation(
        "cargo",
        "[package]",
        "[package]\n# changed",
        file="crate/Cargo.toml",
        cwd="crate",
        cmd=("cargo", "test"),
        expect=expect,
    )


def _cargo_package(root: pathlib.Path) -> None:
    crate = root / "crate"
    (crate / "src").mkdir(parents=True)
    (crate / "tests").mkdir()
    (crate / "Cargo.toml").write_text(
        '[package]\nname = "refunds"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    (crate / "src" / "lib.rs").write_text(
        "#[cfg(test)]\nmod tests {\n    #[test]\n    fn refund_needs_approval() {}\n}\n",
        encoding="utf-8",
    )
    (crate / "tests" / "refunds.rs").write_text(
        "#[test]\nfn external_refund_test() {}\n",
        encoding="utf-8",
    )


def test_cargo_terse_failure_names_are_checked(tmp_path):
    _cargo_package(tmp_path)
    expected = _cargo("tests::refund_needs_approval --- FAILED", "tests::gone --- FAILED")
    assert runners.cargo_stale_names(expected, tmp_path) == ['no test is named "gone"']
    # An example in the documentation is no function of the crate's, so it is not looked for.
    example = _cargo("src/lib.rs - refund (line 9) --- FAILED")
    assert runners.cargo_stale_names(example, tmp_path) == []


def test_cargo_stale_names_check_unit_and_integration_tests(tmp_path):
    _cargo_package(tmp_path)
    assert (
        runners.cargo_stale_names(
            _cargo(
                "test tests::refund_needs_approval ... FAILED",
                "test external_refund_test ... FAILED",
            ),
            tmp_path,
        )
        == []
    )
    assert runners.cargo_stale_names(
        _cargo("test tests::renamed_refund ... FAILED"),
        tmp_path,
    ) == ['no test is named "renamed_refund"']
    assert runners.cargo_stale_names(mutation(cmd="pytest -q"), tmp_path) == []


def test_a_cargo_test_with_cases_an_attribute_or_a_property_is_found(tmp_path):
    _cargo_package(tmp_path)
    (tmp_path / "crate" / "tests" / "more.rs").write_text(
        "#[rstest]\n#[case(1)]\nfn caps(a: u32) {}\n\n"
        "#[tokio::test]\nasync fn waits() {}\n\n"
        "quickcheck! {\n    fn holds(a: u32) -> bool { true }\n}\n",
        encoding="utf-8",
    )

    found = [f"test {name} ... FAILED" for name in ("caps::case_1", "waits", "holds")]
    assert runners.cargo_stale_names(_cargo(*found), tmp_path) == []


def test_a_crate_whose_macro_makes_up_test_names_is_not_judged(tmp_path):
    _cargo_package(tmp_path)
    (tmp_path / "crate" / "tests" / "more.rs").write_text(
        "macro_rules! check {\n    ($name:ident) => {\n        #[test]\n        fn $name() {}\n"
        "    };\n}\ncheck!(caps);\n",
        encoding="utf-8",
    )

    assert runners.cargo_stale_names(_cargo("test caps ... FAILED"), tmp_path) == []


def test_check_finds_a_cargo_test_name_that_is_gone(tmp_path):
    _cargo_package(tmp_path)
    stale = _cargo("test tests::renamed_refund ... FAILED")
    spec = write_spec(tmp_path / "spec.json", stale)
    assert cli.main(["check", str(spec), "--root", str(tmp_path)]) == 1


def _pytest(*expect: str, cwd: str = ""):
    return mutation(cmd="python -m pytest -q", expect=expect, cwd=cwd)


def test_a_pytest_mutation_naming_a_test_that_is_gone_is_stale(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_limits.py").write_text(
        "import pytest\n\n"
        "def test_limit():\n    pass\n\n"
        "async def test_async_limit():\n    pass\n\n"
        "class TestGroup:\n    def test_inside(self):\n        pass\n\n"
        "class TestInherits(Base):\n    pass\n\n"
        "class TestGeneric[T: Row[int]](Base[T]):\n    pass\n\n"
        "test_made = make_test()\n",
        encoding="utf-8",
    )
    for current in (
        "FAILED tests/test_limits.py::test_limit - assert 4 == 3",
        "FAILED tests/test_limits.py::test_limit[case-1]",
        "FAILED tests/test_limits.py::test_async_limit",
        "FAILED tests/test_limits.py::TestGroup::test_inside",
        "FAILED tests/test_limits.py::TestInherits::test_from_the_base",
        "FAILED tests/test_limits.py::TestGeneric::test_from_the_base",
        "FAILED tests/test_limits.py::test_made",
        "ERROR tests/test_limits.py",
        "AssertionError: 4 != 3",
    ):
        assert runners.pytest_stale_names(_pytest(current), tmp_path) == [], current
    assert runners.pytest_stale_names(
        _pytest("FAILED tests/test_limits.py::test_gone"), tmp_path
    ) == ['no test or class is named "test_gone" in tests/test_limits.py']
    assert runners.pytest_stale_names(
        _pytest("FAILED tests/test_limits.py::TestGro::test_inside"), tmp_path
    ) == ['no test or class is named "TestGro" in tests/test_limits.py']
    assert runners.pytest_stale_names(
        _pytest("FAILED tests/test_limits.py::TestGroup::test_gone"), tmp_path
    ) == ['no test or class is named "test_gone" in tests/test_limits.py']
    assert runners.pytest_stale_names(
        _pytest("FAILED tests/test_moved.py::test_limit"), tmp_path
    ) == ["no test file tests/test_moved.py"]


def test_a_pytest_test_path_may_start_at_the_command_folder(tmp_path):
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "backend" / "tests" / "test_x.py").write_text("def test_y():\n    pass\n")
    found = _pytest("FAILED tests/test_x.py::test_y", cwd="backend")
    assert runners.pytest_stale_names(found, tmp_path) == []


def _unittest(*expect: str, target: str = "tests.test_refunds", cwd: str = ""):
    cmd = ("python", "-m", "unittest", *target.split()) if target else ("python", "-m", "unittest")
    return mutation(cmd=cmd, expect=expect, cwd=cwd)


def _unittest_project(root: pathlib.Path, source: str | None = None) -> None:
    tests = root / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "test_refunds.py").write_text(
        source
        or (
            "import unittest\n\n\n"
            "class RefundTest(unittest.TestCase):\n"
            "    def test_needs_approval(self):\n"
            "        pass\n"
        ),
        encoding="utf-8",
    )


def test_a_unittest_mutation_naming_a_method_that_is_gone_is_stale(tmp_path):
    _unittest_project(tmp_path)
    for current in (
        "FAIL: test_needs_approval",
        "ERROR: test_needs_approval (tests.test_refunds.RefundTest.test_needs_approval)",
        "FAILED (failures=1)",
        "ERROR: tests.broken (unittest.loader._FailedTest.tests.broken)",
    ):
        assert runners.unittest_stale_names(_unittest(current), tmp_path) == [], current
    assert runners.unittest_stale_names(_unittest("FAIL: test_was_renamed"), tmp_path) == [
        'no test is named "test_was_renamed"'
    ]
    assert runners.unittest_stale_names(_unittest("ERROR: test_was_deleted"), tmp_path) == [
        'no test is named "test_was_deleted"'
    ]
    # A class, a method, a path and a second module all name the same file.
    for target in (
        "tests.test_refunds.RefundTest",
        "tests.test_refunds.RefundTest.test_needs_approval",
        "tests/test_refunds.py",
        "-v tests.test_refunds",
        "-k approval tests.test_refunds",
    ):
        stale = _unittest("FAIL: test_was_renamed", target=target)
        assert runners.unittest_stale_names(stale, tmp_path) == [
            'no test is named "test_was_renamed"'
        ], target
    assert runners.unittest_stale_names(mutation(cmd="pytest -q"), tmp_path) == []


def test_a_unittest_check_skips_what_it_cannot_resolve(tmp_path):
    _unittest_project(tmp_path)
    gone = "FAIL: test_was_renamed"
    # Discovery and a command naming no module run tests this check cannot list.
    for target in ("discover", "discover -s tests", ""):
        assert runners.unittest_stale_names(_unittest(gone, target=target), tmp_path) == []
    # A module that is not a file under the spec's folder may hold the method,
    # and a package may re-export its tests from modules not read here.
    (tmp_path / "tests" / "__init__.py").write_text("", encoding="utf-8")
    for target in ("tests.test_moved", "tests.test_refunds tests.test_moved", "tests"):
        assert runners.unittest_stale_names(_unittest(gone, target=target), tmp_path) == []
    # The module is looked for under the folder the command runs in.
    backend = tmp_path / "backend"
    _unittest_project(backend)
    assert runners.unittest_stale_names(_unittest(gone, cwd="backend"), tmp_path) == [
        'no test is named "test_was_renamed"'
    ]


def test_a_unittest_method_may_be_inherited_is_not_called_missing(tmp_path):
    gone = "FAIL: test_from_the_base"
    _unittest_project(
        tmp_path,
        "import unittest\n\n\nclass RefundTest(RefundBase, unittest.TestCase):\n    pass\n",
    )
    assert runners.unittest_stale_names(_unittest(gone), tmp_path) == []
    target = "tests.test_refunds.RefundTest"
    assert runners.unittest_stale_names(_unittest(gone, target=target), tmp_path) == []
    # TestCase imported from unittest inherits no test method either.
    _unittest_project(
        tmp_path,
        "from unittest import TestCase\n\n\nclass RefundTest(TestCase):\n    pass\n",
    )
    assert runners.unittest_stale_names(_unittest(gone), tmp_path) == [
        'no test is named "test_from_the_base"'
    ]


def test_check_finds_a_unittest_method_that_is_gone(tmp_path):
    root = guarded(tmp_path)
    _unittest_project(root)
    spec = write_spec(
        root / "spec.json",
        mutation(
            cmd=("python", "-m", "unittest", "tests.test_refunds"),
            expect=("FAIL: test_was_renamed",),
        ),
    )
    assert cli.main(["check", str(spec), "--root", str(root)]) == 1
    fresh = write_spec(
        root / "spec.json",
        mutation(
            cmd=("python", "-m", "unittest", "tests.test_refunds"),
            expect=("FAIL: test_needs_approval",),
        ),
    )
    assert cli.main(["check", str(fresh), "--root", str(root)]) == 0


def test_check_finds_a_jest_mutation_with_a_renamed_test(tmp_path, monkeypatch):
    root = guarded(tmp_path)

    def must_not_run(*args, **kwargs):
        raise AssertionError("check must not execute Jest")

    monkeypatch.setattr("subprocess.Popen", must_not_run)
    tests = root / "tests"
    tests.mkdir()
    (tests / "refund.test.js").write_text(
        """import {describe, test, it} from '@jest/globals';
        describe("refund", () => {
            describe('an exception', function () {
                test.only(/* old title removed */ "requires approval", () => {});
            });
            it('allows a small amount', () => {});
        });
        describe('another suite', () => {
            it('needs approval', () => {});
        });
        """,
        encoding="utf-8",
    )
    spec = root / "spec.json"
    for title, status in (
        ("refund \u203a an exception \u203a requires approval", 0),
        ("refund \u203a allows a small amount", 0),
        ("another suite \u203a needs approval", 0),
        ("refund \u203a allows a small", 0),  # expect is a substring of the failure line
        ("refund \u203a an exception \u203a needs approval", 1),
        ("old refund suite \u203a allows a small amount", 1),
    ):
        write_spec(
            spec, mutation(cmd="npx jest --runInBand tests/refund.test.js", expect=(f"● {title}",))
        )
        assert cli.main(["check", str(spec), "--root", str(root)]) == status, title


def test_check_finds_a_vitest_mutation_with_a_renamed_test(tmp_path):
    root = guarded(tmp_path)
    tests = root / "frontend"
    tests.mkdir()
    (tests / "refunds.spec.mjs").write_text('describe("refund", () => it("new name", () => {}));\n')
    (tests / "other.spec.ts").write_text('describe("refund", () => it("old name", () => {}));\n')
    cmd = ("vitest", "run", "refunds.spec.mjs", "other.spec.ts")
    valid = "FAIL  refunds.spec.mjs > refund > new name"
    next_file = "FAIL  other.spec.ts > refund > old name"
    status_only = "FAIL  refunds.spec.mjs [ refunds.spec.mjs ]"
    old = "FAIL  refunds.spec.mjs > refund > old name"
    no_suite = "FAIL  refunds.spec.mjs > old suite > new name"
    problems = check.problems(
        mutation(cmd=cmd, cwd="frontend", expect=(valid, next_file, status_only, old, no_suite)),
        root,
    )
    assert problems == [
        'no test is named "refund > old name" in frontend/refunds.spec.mjs',
        'no test is named "old suite > new name" in frontend/refunds.spec.mjs',
    ]


def test_js_name_check_ignores_comments_strings_and_unrelated_test_like_methods(tmp_path):
    root = guarded(tmp_path)
    (root / "t.test.js").write_text(
        """/* test("fake block", () => {}); */
        // test('fake line', () => {});
        const stub = "test('fake string', () => {});";
        compare.test("not a test", 1);
        test("it's still here", () => {});""",
        encoding="utf-8",
    )
    spec = mutation(
        cmd=("jest", "--runTestsByPath", "t.test.js"),
        expect=(
            "● it's still here",
            "● fake block",
            "● fake line",
            "● fake string",
            "● not a test",
        ),
    )
    assert check.problems(spec, root) == [
        f'no test is named "{name}"'
        for name in ("fake block", "fake line", "fake string", "not a test")
    ]


def test_js_name_check_skips_dynamic_and_ambiguous_names(tmp_path):
    root = guarded(tmp_path)
    source = root / "t.test.ts"
    spec = mutation(cmd=("npx", "jest", "t.test.ts"), expect=("● generated at run time",))
    for declaration in (
        "test(title, () => {});",
        "test('generated ' + title, () => {});",
        "test(`${title}`, () => {});",
        "describe(title, () => it('at run time', () => {}));",
        "describe.each(cases)('suite %s', () => it('case', () => {}));",
        "test.concurrent.each(cases)('case %s', () => {});",
        "test.each`name\n${'generated'}`('$name', () => {});",
        "import { test as define } from '@jest/globals'; define(title, () => {});",
        "import * as jest from '@jest/globals'; jest.it(title, () => {});",
        "const define = it; define(title, () => {});",
        "require('@jest/globals').test(title, () => {});",
        "const j = require('@jest/globals'); j.test(title, () => {});",
    ):
        source.write_text("test('a known name', () => {});\n" + declaration, encoding="utf-8")
        assert check.problems(spec, root) == [], declaration


def test_js_name_check_does_not_guess_runner_targets(tmp_path):
    root = guarded(tmp_path)
    (root / "a.spec.mjs").write_text("test('old name', () => {});\n")
    for cmd in (
        "npm run jest -- a.spec.mjs",
        "jest",
        "jest a.spec.mjs src",
        "jest --config a.spec.mjs",
        "jest --projects a.spec.mjs",
    ):
        assert check.problems(mutation(cmd=cmd, expect=("● old name",)), root) == [], cmd


def test_js_name_check_uses_quoted_paths_and_skips_config_files(tmp_path):
    root = guarded(tmp_path)
    package = root / "frontend"
    package.mkdir()
    (package / "two words.spec.ts").write_text("it('new title', () => {});\n")
    (package / "config.mjs").write_text("it('old title', () => {});\n")
    sample = mutation(
        cmd='cd frontend && npx vitest run --config config.mjs "two words.spec.ts"',
        expect=("FAIL  two words.spec.ts > new title", "FAIL  two words.spec.ts > old title"),
    )
    assert check.problems(sample, root) == [
        'no test is named "old title" in frontend/two words.spec.ts'
    ]


def test_js_names_are_reread_after_an_edit(tmp_path):
    root = guarded(tmp_path)
    test = root / "item.test.cjs"
    test.write_text("test('first', () => {});\n", encoding="utf-8")
    sample = mutation(cmd="jest item.test.cjs", expect=("● first",))
    assert check.problems(sample, root) == []
    test.write_text("test('a different title', () => {});\n", encoding="utf-8")
    assert check.problems(sample, root) == ['no test is named "first"']
    test.write_text("// All the tests were deleted.\n", encoding="utf-8")
    assert check.problems(sample, root) == ['no test is named "first"']


def test_check_finds_a_renamed_rspec_example(tmp_path):
    guarded(tmp_path)
    spec = tmp_path / "refund_spec.rb"
    spec.write_text(
        "RSpec.describe 'refund' do\n"
        '  context "pending" do\n'
        "    it 'needs approval' do\n"
        "      expect(true).to eq(true)\n"
        "    end\n"
        "  end\n"
        "  specify 'outside' do\n"
        "  end\n"
        "end\n",
        encoding="utf-8",
    )

    def problems(line, title):
        return check.problems(
            mutation(
                cmd=("bundle", "exec", "rspec", spec.name),
                expect=(f"rspec ./{spec.name}:{line} # {title}",),
            ),
            tmp_path,
        )

    assert not problems(3, "refund pending needs approval")
    assert not problems(7, "refund outside")
    assert problems(3, "refund pending renamed") == [
        'no example is named "refund pending renamed" in refund_spec.rb'
    ]
    assert problems(4, "refund pending needs approval") == [
        '"refund pending needs approval" now starts on line 3 of refund_spec.rb'
    ]
    spec.write_text('example "case #{id}" do\nend\n', encoding="utf-8")
    assert not problems(1, "case 1")


def test_rspec_setup_keeps_example_names_and_lines(tmp_path):
    root = guarded(tmp_path)
    spec = root / "refund_spec.rb"
    for setup in (
        "let(:refund) { Refund.new }",
        "let!(:refund) { create(:refund, status: 'pending') }",
        "subject { described_class.new(refund) }",
        "subject(:refund) { Refund.new }",
        "before do\n  refund.save!\nend",
        "after(:each) do\n  refund.destroy!\nend",
        "around do |example|\n  example.run\nend",
    ):
        spec.write_text(
            "RSpec.describe 'refund' do\n"
            "  context 'pending' do\n"
            f"    {setup}\n"
            "    it 'needs approval' do\n"
            "    end\n"
            "  end\n"
            "end\n",
            encoding="utf-8",
        )
        line = 4 + setup.count("\n")
        sample = mutation(
            cmd=("rspec", spec.name),
            expect=(
                f"rspec ./{spec.name}:{line} # refund pending needs approval",
                f"rspec ./{spec.name}:3 # refund pending needs approval",
                f"rspec ./{spec.name}:3 # refund pending renamed",
            ),
        )
        assert check.problems(sample, root) == [
            f'"refund pending needs approval" now starts on line {line} of refund_spec.rb',
            'no example is named "refund pending renamed" in refund_spec.rb',
        ], setup


def test_rspec_skips_the_whole_file_when_setup_is_unclear(tmp_path):
    root = guarded(tmp_path)
    spec = root / "refund_spec.rb"
    sample = mutation(
        cmd=("rspec", spec.name), expect=("rspec ./refund_spec.rb:2 # refund missing",)
    )
    for setup in (
        "let(:refund) { build(:refund) }; it('missing') { pass }",
        "subject { it 'missing' }",
        "let(:refund) { build(:refund }",
        "before do\n  save(refund\nend",
        "before do\n  it 'missing' do\n  end\nend",
        "after do\n  refund.destroy!",
        "around do |example|\n  wrap do\n    example.run\n  end\nend",
        'before do\n  log("#{name}")\nend',
        "before do\n  message = <<~TEXT\nend\nTEXT\nend",
        "let(:refund) { Refund.new }\ninclude_examples 'more refunds'",
    ):
        spec.write_text(
            f"describe 'refund' do\n  it 'known' do\n  end\n  {setup}\nend\n", encoding="utf-8"
        )
        assert check.problems(sample, root) == [], setup


def test_check_finds_a_node_test_name_that_is_gone(tmp_path, monkeypatch):
    root = guarded(tmp_path)

    def must_not_run(*args, **kwargs):
        raise AssertionError("check must not execute Node")

    monkeypatch.setattr("subprocess.Popen", must_not_run)
    (root / "refund tests.mjs").write_text(
        """import { describe, it } from 'node:test';
        describe('refund', () => {
            it('requires approval', () => {});
        });
        // it('old title', () => {});
        """,
        encoding="utf-8",
    )
    (root / "other.test.cjs").write_text(
        "const test = require('node:test'); test('another title', () => {});",
        encoding="utf-8",
    )
    cmd = ("node", "--test", "--test-reporter=tap", "refund tests.mjs", "other.test.cjs")
    found = mutation(cmd=cmd, expect=("not ok", "refund", "requires approval", "another title"))
    assert check.problems(found, root) == []
    stale = mutation(cmd=cmd, expect=("not ok", "old title"))
    assert check.problems(stale, root) == ['no test is named "old title"']
    assert check.problems(mutation(cmd=cmd, expect=("✖",)), root) == []


def test_node_name_check_skips_ambiguous_calls_and_paths(tmp_path):
    root = guarded(tmp_path)
    source = root / "t.test.js"
    explicit = ("node.exe", "--test", "--test-reporter", "tap", "t.test.js")
    for declaration in (
        "test(title, () => {});",
        "test('known', async (t) => { await t.test(title, () => {}); });",
        "import { test as register } from 'node:test'; register(title, () => {});",
        "import register from 'node:test'; register(title, () => {});",
        "import * as nodeTests from 'node:test'; nodeTests.test(title, () => {});",
        "const { test: register } = require('node:test'); register(title, () => {});",
        "const register = require('node:test'); register(title, () => {});",
    ):
        source.write_text(declaration, encoding="utf-8")
        spec = mutation(cmd=explicit, expect=("not ok", "generated"))
        assert check.problems(spec, root) == [], declaration
    source.write_text("test('known', () => {});", encoding="utf-8")
    for cmd in (
        ("node", "--test"),
        ("node", "--test", "missing.test.js", "t.test.js"),
        ("node", "--test", "*.test.js"),
        ("npm", "run", "test", "--", "t.test.js"),
        ("node", "--test", "--unknown", "t.test.js"),
        ("node", "--test", "--test-reporter", "t.test.js"),
    ):
        assert check.problems(mutation(cmd=cmd, expect=("not ok", "old title")), root) == [], cmd
    assert check.problems(mutation(cmd=explicit, expect=("not ok", "old title")), root) == [
        'no test is named "old title"'
    ]


def test_check_reports_expect_durations_without_running(tmp_path):
    root = guarded(tmp_path)
    ran = python("import pathlib; pathlib.Path('ran.txt').write_text('ran')")
    for text in (
        "--- FAIL: TestRefundNeedsApproval (0.00s)",
        "Failed NeedsApproval [137 ms]",
        "Failed NeedsApproval [< 1 ms]",
        "Test Case '-[RefundTests needsApproval]' failed (0.001 seconds).",
        'Test "needs approval" failed after 0.001 seconds.',
    ):
        timed = mutation("timed", "limit = 3", "limit = 4", cmd=ran, expect=(text,))
        found = check.problems(timed, root)
        assert len(found) == 1, text
        assert text in found[0]
        assert "leave the duration out" in found[0]
    assert not (root / "ran.txt").exists()


def test_dotnet_and_swift_durations_are_reported_and_removed():
    for failure, duration in (
        ("Failed NeedsApproval", "[1 s]"),
        ("Failed NeedsApproval", "[1 m 2 s]"),
        ("Failed NeedsApproval", "[2 m]"),
        ("Failed NeedsApproval", "[1 h 3 m]"),
        ("(fail) refund > needs approval", "[0.90ms]"),
        ('✘ Test "needs approval" failed', "after 0.001 seconds with 1 issue."),
        ('✘ Test "needs approval" failed', "after 2 seconds with 3 issues."),
        (
            '✘ Test "needs approval" failed',
            "after 0.001 seconds with 2 issues (including 1 known issue).",
        ),
    ):
        line = f"{failure} {duration}"
        assert runners.timed_expects(mutation(expect=(line,)))
        assert runners.without_durations(line).strip() == failure


def test_timed_expects_only_reports_duration_shapes():
    stable = (
        "expected 3, got 4",
        "--- FAIL: TestRefundNeedsApproval",
        "Failed NeedsApproval",
        "expected [137]",
        "version (1.2)",
        "retry after 3 attempts",
        "retry after 3 seconds with backoff",
        "expected [1 step]",
        "expected [2 h 1]",
        "FAILED tests/test_cache.py::test_ttl[30 s]",
        "FAILED tests/test_cache.py::test_ttl[0.50ms]",
        "a window of [5m]",
    )
    timed = ("case (12s)", "case [1.25 ms]", "case after 2 seconds.", "✖ caps (1.234ms)")
    found = runners.timed_expects(mutation(expect=stable + timed))
    assert len(found) == len(timed)
    assert all(text in problem for text, problem in zip(timed, found, strict=True))
    assert runners.timed_expects(mutation(expect=stable)) == []
    assert runners.timed_expects(mutation(expect=())) == []


_PHPUNIT_TEST_FILE = """<?php
namespace Tests;

use PHPUnit\\Framework\\Attributes\\DataProvider;
use PHPUnit\\Framework\\Attributes\\Test;
use PHPUnit\\Framework\\TestCase;

final class RefundTest extends TestCase
{
    public function testNeedsApproval(): void {}

    #[Test]
    #[DataProvider('amounts')]
    public function allowsSmallAmounts(int $amount): void {}

    /**
     * @test
     */
    public function rejectsNegative(): void {}

    public static function amounts(): array { return [[1]]; }

    private function helper(): void {}
}
"""


def _phpunit(cmd: str, *expect: str, cwd: str = ""):
    return mutation(cmd=cmd, expect=expect, cwd=cwd)


def test_check_finds_a_phpunit_test_that_is_gone(tmp_path, monkeypatch):
    root = guarded(tmp_path)

    def must_not_run(*args, **kwargs):
        raise AssertionError("check must not execute PHPUnit")

    monkeypatch.setattr("subprocess.Popen", must_not_run)
    (root / "tests").mkdir()
    (root / "tests" / "RefundTest.php").write_text(_PHPUNIT_TEST_FILE, encoding="utf-8")
    for cmd in (
        "vendor/bin/phpunit tests/RefundTest.php",
        "phpunit --bootstrap vendor/autoload.php -c phpunit.xml tests/RefundTest.php",
    ):
        for current in (
            "Tests\\RefundTest::testNeedsApproval",
            "1) Tests\\RefundTest::allowsSmallAmounts with data set #0",
            'Tests\\RefundTest::allowsSmallAmounts with data set "small"',
            "Tests\\RefundTest::rejectsNegative",
            "Tests\\RefundTest::TESTNEEDSAPPROVAL",
            "Failed asserting that 4 is identical to 3.",
        ):
            assert check.problems(_phpunit(cmd, current), root) == [], (cmd, current)
        assert check.problems(_phpunit(cmd, "Tests\\RefundTest::testGone"), root) == [
            'no test is named "testGone"'
        ], cmd
    cmd = "vendor/bin/phpunit tests/RefundTest.php"
    assert check.problems(_phpunit(cmd, "Tests\\RefundTest::helper"), root) == [
        'no test is named "helper"'
    ]


def test_phpunit_names_follow_the_command_folder(tmp_path):
    (tmp_path / "api" / "tests").mkdir(parents=True)
    (tmp_path / "api" / "tests" / "RefundTest.php").write_text(_PHPUNIT_TEST_FILE, encoding="utf-8")
    cmd = "vendor/bin/phpunit tests/RefundTest.php"
    current = _phpunit(cmd, "Tests\\RefundTest::testNeedsApproval", cwd="api")
    assert runners.phpunit_stale_names(current, tmp_path) == []
    gone = _phpunit(cmd, "Tests\\RefundTest::testGone", cwd="api")
    assert runners.phpunit_stale_names(gone, tmp_path) == ['no test is named "testGone"']


def test_phpunit_name_check_skips_what_it_cannot_resolve(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "RefundTest.php").write_text(_PHPUNIT_TEST_FILE, encoding="utf-8")
    (tests / "InheritedTest.php").write_text(
        "<?php\nfinal class InheritedTest extends BaseRefundTest\n{\n}\n", encoding="utf-8"
    )
    (tests / "TraitTest.php").write_text(
        "<?php\nuse PHPUnit\\Framework\\TestCase;\n\n"
        "final class TraitTest extends TestCase\n{\n    use RefundChecks;\n}\n",
        encoding="utf-8",
    )
    gone = "Tests\\RefundTest::testGone"
    for cmd in (
        "vendor/bin/phpunit",
        "vendor/bin/phpunit tests",
        "vendor/bin/phpunit --filter testGone tests/RefundTest.php",
        "vendor/bin/phpunit --filter=testGone tests/RefundTest.php",
        "vendor/bin/phpunit tests/MovedTest.php",
        "vendor/bin/phpunit tests/InheritedTest.php",
        "vendor/bin/phpunit tests/RefundTest.php tests/InheritedTest.php",
        "vendor/bin/phpunit tests/TraitTest.php",
        "python -m pytest tests/RefundTest.php",
    ):
        assert runners.phpunit_stale_names(_phpunit(cmd, gone), tmp_path) == [], cmd


def test_check_finds_a_swift_test_name_that_is_gone(tmp_path):
    root = guarded(tmp_path)
    tests = root / "Tests" / "RefundTests"
    tests.mkdir(parents=True)
    (tests / "RefundTests.swift").write_text(
        "import XCTest\n"
        "final class RefundTests: XCTestCase {\n"
        "    func testNeedsApproval() {}\n"
        "}\n"
        "class BaseTests: XCTestCase {\n"
        "    func testShared() {}\n"
        "}\n"
        "class ChildTests: BaseTests {}\n",
        encoding="utf-8",
    )
    (tests / "RefundTests+Where.swift").write_text(
        "extension RefundTests where Self: AnyObject {\n    func testFromWhere() {}\n}\n",
        encoding="utf-8",
    )
    (tests / "RefundTests+Extra.swift").write_text(
        "extension RefundTests {\n    func testFromExtension() {}\n}\n",
        encoding="utf-8",
    )

    def problems(*expects):
        return check.problems(mutation(cmd="swift test", expect=expects), root)

    assert problems("Test Case 'RefundTests.testNeedsApproval' failed") == []
    assert problems("Test Case 'RefundTests.testFromExtension' failed") == []
    assert problems("Test Case 'RefundTests.testFromWhere' failed") == []
    assert problems("Test Case 'RefundTests.testRemoved' failed") == [
        'no test is named "RefundTests.testRemoved"'
    ]
    assert problems("Test Case 'MissingTests.testAnything' failed") == [
        'no test is named "MissingTests.testAnything"'
    ]
    assert problems("Test Case 'ChildTests.testShared' failed") == []
    assert problems('✘ Test "needs approval" failed') == []


def test_swift_names_follow_the_package_path(tmp_path):
    root_tests = tmp_path / "Tests" / "RootTests"
    root_tests.mkdir(parents=True)
    (root_tests / "RootTests.swift").write_text(
        "import XCTest\nfinal class RootTests: XCTestCase {}\n", encoding="utf-8"
    )
    core = tmp_path / "Packages" / "Core" / "Tests" / "CoreTests"
    core.mkdir(parents=True)
    (core / "CoreTests.swift").write_text(
        "import XCTest\nfinal class CoreTests: XCTestCase {\n    func testCore() {}\n}\n",
        encoding="utf-8",
    )
    for cmd in (
        "swift test --package-path Packages/Core",
        "swift test --package-path=Packages/Core",
    ):
        current = mutation(cmd=cmd, expect=("Test Case 'CoreTests.testCore' failed",))
        assert runners.swift_stale_names(current, tmp_path) == [], cmd
        gone = mutation(cmd=cmd, expect=("Test Case 'CoreTests.testGone' failed",))
        assert runners.swift_stale_names(gone, tmp_path) == [
            'no test is named "CoreTests.testGone"'
        ], cmd


_XUNIT_TEST_FILE = """using Xunit;

namespace Refunds.Tests;

public class RefundTest : IClassFixture<Database>
{
    [Fact]
    public void NeedsApproval() { Assert.True(Helper()); }

    [Theory]
    [InlineData(1)]
    public async Task AllowsSmall(int amount) { }

    private bool Helper() => true;

    public class Nested
    {
        [Fact] public void Deep() { }
    }
}
"""

_NUNIT_TEST_FILE = """namespace Shop.Tests {
    public class CartTests {
        [Test] public void Adds() { }

        [TestCase(1, 2)]
        public void Sums(int a, int b) { }
    }
}
"""


_PRIMARY_TEST_FILE = """namespace Refunds.Tests;

public class PrimaryTest(Database db) : IClassFixture<Database>
{
    [Fact]
    public void Connects() { }

    [Theory]
    [InlineData(new[] { 1, 2 })]
    public void Sums(int[] values) { }

    [Theory]
    [InlineData("a]b")]
    public void Parses(string text) { }
}
"""


def _dotnet(cmd: str, *expect: str, cwd: str = ""):
    return mutation(cmd=cmd, expect=expect, cwd=cwd)


def _dotnet_project(root, folder: str = "tests/Refunds.Tests"):
    project = root / folder
    project.mkdir(parents=True)
    (project / "Refunds.Tests.csproj").write_text("<Project />\n", encoding="utf-8")
    (project / "RefundTest.cs").write_text(_XUNIT_TEST_FILE, encoding="utf-8")
    (project / "CartTests.cs").write_text(_NUNIT_TEST_FILE, encoding="utf-8")
    (project / "PrimaryTest.cs").write_text(_PRIMARY_TEST_FILE, encoding="utf-8")
    (project / "obj").mkdir()
    (project / "obj" / "Stale.cs").write_text(
        "namespace Refunds.Tests;\npublic class RefundTest { [Fact] public void Gone() { } }\n",
        encoding="utf-8",
    )
    return project


def test_check_finds_a_dotnet_test_that_is_gone(tmp_path, monkeypatch):
    root = guarded(tmp_path)

    def must_not_run(*args, **kwargs):
        raise AssertionError("check must not execute dotnet")

    monkeypatch.setattr("subprocess.Popen", must_not_run)
    _dotnet_project(root)
    for cmd in (
        "dotnet test tests/Refunds.Tests",
        "dotnet test tests/Refunds.Tests/Refunds.Tests.csproj -c Release --filter Refund",
    ):
        for current in (
            "Failed Refunds.Tests.RefundTest.NeedsApproval",
            "Failed Refunds.Tests.RefundTest.AllowsSmall(amount: 1)",
            "Failed Shop.Tests.CartTests.Adds",
            "Failed Shop.Tests.CartTests.Sums(1,2)",
            "Failed Refunds.Tests.PrimaryTest.Connects",
            "Failed Refunds.Tests.PrimaryTest.Sums",
            "Failed Refunds.Tests.PrimaryTest.Parses",
            "Assert.Equal() Failure",
        ):
            assert check.problems(_dotnet(cmd, current), root) == [], (cmd, current)
        for gone in (
            "Refunds.Tests.RefundTest.Gone",
            "Refunds.Tests.RefundTest.Helper",
            "Refunds.Tests.RefundTest.Deep",
            "Other.Tests.RefundTest.NeedsApproval",
        ):
            assert check.problems(_dotnet(cmd, f"Failed {gone}"), root) == [
                f'no test is named "{gone}"'
            ], (cmd, gone)


def test_dotnet_names_follow_the_command_folder(tmp_path):
    _dotnet_project(tmp_path)
    cwd = "tests/Refunds.Tests"
    current = _dotnet("dotnet test", "Failed Refunds.Tests.RefundTest.NeedsApproval", cwd=cwd)
    assert runners.dotnet_stale_names(current, tmp_path) == []
    gone = _dotnet("dotnet test", "Failed Refunds.Tests.RefundTest.Gone", cwd=cwd)
    assert runners.dotnet_stale_names(gone, tmp_path) == [
        'no test is named "Refunds.Tests.RefundTest.Gone"'
    ]


def test_dotnet_name_check_skips_what_it_cannot_resolve(tmp_path):
    project = _dotnet_project(tmp_path)
    (project / "Inherited.cs").write_text(
        "namespace Refunds.Tests;\npublic class InheritedTest : RefundBase { }\n", encoding="utf-8"
    )
    (project / "Partial.cs").write_text(
        "namespace Refunds.Tests;\n"
        "public partial class PartialTest { [Fact] public void Here() { } }\n",
        encoding="utf-8",
    )
    (project / "Named.cs").write_text(
        "namespace Refunds.Tests;\n"
        "public class NamedTest\n{\n"
        '    [Fact(DisplayName = "Refund.approval needs a manager")]\n'
        "    public void NeedsApproval() { }\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "Refunds.sln").write_text("\n", encoding="utf-8")
    for cmd, name in (
        ("dotnet test tests/Refunds.Tests", "Refunds.Tests.InheritedTest.Gone"),
        ("dotnet test tests/Refunds.Tests", "Refunds.Tests.PartialTest.Gone"),
        ("dotnet test tests/Refunds.Tests", "Refunds.Tests.RefundTest+Nested.Gone"),
        ("dotnet test tests/Refunds.Tests", "Refunds.Tests.Nested.Gone"),
        ("dotnet test tests/Refunds.Tests", "Refund.approval needs a manager"),
        ("dotnet test", "Refunds.Tests.RefundTest.Gone"),
        ("dotnet test Refunds.sln", "Refunds.Tests.RefundTest.Gone"),
        ("dotnet test tests/Missing", "Refunds.Tests.RefundTest.Gone"),
        ("python -m pytest tests", "Refunds.Tests.RefundTest.Gone"),
    ):
        assert runners.dotnet_stale_names(_dotnet(cmd, f"Failed {name}"), tmp_path) == [], (
            cmd,
            name,
        )
    gone = _dotnet("dotnet test tests/Refunds.Tests", "Failed Refunds.Tests.RefundTest.Gone")
    assert runners.dotnet_stale_names(gone, tmp_path) == [
        'no test is named "Refunds.Tests.RefundTest.Gone"'
    ]
