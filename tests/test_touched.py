"""touched: which tests a changed line belongs to, in each language from-commit reads."""

from __future__ import annotations

import time

import pytest

from seeitfail import runners, touched
from seeitfail.diff import Change


def names(path: str, text: str, marked: str, runner: str) -> list[str]:
    """The tests that a change to each line of [text] holding [marked] belongs to."""
    lines = [number for number, line in enumerate(text.split("\n")) if marked in line]
    assert lines
    ranges = tuple((number, number, number, number + 1) for number in lines)
    return touched.names(Change(path, "before", text, ranges=ranges), runner)


def python(text: str, marked: str = "HERE") -> list[str]:
    return names("tests/test_refunds.py", text, marked, runners.PYTEST)


def go(text: str, marked: str = "HERE") -> list[str]:
    return names("refunds_test.go", text, marked, runners.GO)


def javascript(text: str, marked: str = "HERE", path: str = "refunds.test.js") -> list[str]:
    return names(path, text, marked, runners.JEST)


def test_a_test_in_a_class_is_named_as_pytest_names_it():
    text = (
        "class TestRefunds:\n    class TestCap:\n        def test_capped(self):\n            HERE\n"
    )

    assert python(text) == ["TestRefunds::TestCap::test_capped"]


def test_a_class_of_unittest_holds_tests_whatever_its_name():
    text = "class {}:\n    def test_capped(self):\n        HERE\n"

    assert python(text.format("Refunds(unittest.TestCase)")) == ["Refunds::test_capped"]
    assert python(text.format("Refunds")) == []


def test_the_cases_of_a_parametrised_test_are_the_tests_own():
    text = (
        "def test_part():\n    pass\n\n\n"
        "@pytest.mark.parametrize(\n    'paid',\n    [\n        10,\n        HERE,\n    ],\n)\n"
        "def test_capped(paid):\n    pass\n"
    )

    assert python(text) == ["test_capped"]


def test_a_helper_inside_a_test_is_part_of_it_and_one_beside_it_is_not():
    inside = "def test_capped():\n    def pay():\n        HERE\n\n    pay()\n"
    beside = "def test_capped():\n    pay()\n\n\ndef pay():\n    HERE\n"

    assert python(inside) == ["test_capped"]
    assert python(beside) == []


def test_python_that_does_not_parse_names_no_test():
    assert python("def test_capped():\n    print 'HERE'\n") == []


def test_a_byte_order_mark_hides_no_test():
    assert python("\ufeffdef test_capped():\n    HERE\n") == ["test_capped"]


def test_a_go_function_ends_where_its_last_bracket_stands():
    text = (
        "func TestPart(t *testing.T) {\n\tif x {\n\t}\n\tt.Log() // part\n}\n\n"
        "var cases = []int{\n\t1, // table\n}\n\n"
        "func FuzzCap(f *testing.F) {\n\tf.Add(1) // cap\n}\n"
    )

    assert go(text, "part") == ["TestPart"]
    assert go(text, "table") == []
    assert go(text, "// cap") == ["FuzzCap"]


def test_a_method_of_a_go_test_suite_is_not_named():
    assert go("func (s *Suite) TestCapped() {\n\ts.Equal(1, 1) // HERE\n}\n") == []


def test_a_javascript_title_is_kept_whole():
    text = (
        "test('--inspect=[::1] then bump port', () => {\n  one();\n});\n"
        'it.only("the customer\\\'s cap", () => {\n  two();\n});\n'
        "test(`a plain template`, () => {\n  three();\n});\n"
    )

    assert javascript(text, "one") == ["--inspect=[::1] then bump port"]
    assert javascript(text, "two") == ["the customer's cap"]
    assert javascript(text, "three") == ["a plain template"]


def test_a_table_beside_the_tests_belongs_to_none_of_them():
    text = (
        "test('falsy value', () => {\n  check();\n});\n\n"
        "const cases = {\n  'foo/': 'foo', // HERE\n};\n"
        "for (const input in cases) {\n  test(input, () => {});\n}\n"
    )

    assert javascript(text) == []


@pytest.mark.parametrize(
    "head",
    [
        "test(input, () => {",
        "test(`refunds ${amount}`, () => {",
        "test('refunds ' + amount, () => {",
        "test('two\\nlines', () => {",
        "test.each([[1, 2]])('refunds %i', (paid) => {",
        "test.each`\n  paid | back\n  ${1} | ${2}\n`('refunds $paid', ({ paid }) => {",
    ],
)
def test_a_title_worked_out_as_the_test_runs_has_no_name(head):
    text = "test('before', () => {});\n" + head + "\n  HERE();\n});\n"

    assert javascript(text) == [""]


def test_a_test_with_a_condition_first_has_the_title_after_it():
    text = "test.skipIf(process.platform === 'win32')('caps', () => {\n  HERE();\n});\n"

    assert javascript(text) == ["caps"]


def test_the_innermost_test_is_the_one_that_changed():
    text = (
        "test('refunds', async (t) => {\n  await t.test('caps', () => {\n    HERE();\n  });\n});\n"
    )

    assert javascript(text) == ["caps"]


def test_what_only_looks_like_a_test_is_none():
    text = "assert(/^a/.test('HERE'));\ntest.describe('refunds', () => {\n  HERE();\n});\n"

    assert javascript(text) == []


def test_a_bracket_in_a_string_or_a_comment_ends_no_test():
    text = "test('caps :)', () => {\n  say(')))'); // )))\n  HERE();\n});\n"

    assert javascript(text) == ["caps :)"]


def dart(text: str) -> list[str]:
    """The tests that the lines of [text] holding HERE belong to."""
    lines = text.split("\n")
    ranges = tuple((n, n, n, n + 1) for n, line in enumerate(lines) if "HERE" in line)
    return touched.names(Change("test/a_test.dart", "", text, ranges=ranges), runners.DART)


@pytest.mark.parametrize("call", ["test", "testWidgets", "blocTest<Cart, int>", "testGoldens"])
def test_a_dart_test_is_named_with_its_groups(call):
    text = (
        "void main() {\n  group('refunds', () {\n    group('caps', () {\n"
        f"      {call}('part', () {{\n        HERE();\n      }});\n    }});\n"
        "    test('all', () => HERE());\n  });\n  test('none', () => HERE());\n}\n"
    )

    assert dart(text) == ["refunds caps part", "refunds all", "none"]


def test_a_dart_title_is_read_as_dart_reads_it():
    text = "test(r'a\\b' \" it's\"\n    ' \\'c\\' \\$5', () {\n  HERE();\n});\n"

    assert dart(text) == ["a\\b it's 'c' $5"]


def test_a_dart_title_may_write_a_character_by_its_code():
    text = "test('a\\u2019s \\x41 \\u{1F600} \\uD83D\\uDE00 \\\\u2019', () {\n  HERE();\n});\n"

    assert dart(text) == ["a\u2019s A \U0001f600 \U0001f600 \\u2019"]


@pytest.mark.parametrize("title", ["'caps $amount'", "'caps ' + amount", "title"])
def test_a_dart_title_worked_out_as_it_runs_is_not_a_name(title):
    assert dart(f"test({title}, () {{\n  HERE();\n}});\n") == [""]


def test_a_long_dart_title_is_read_at_once():
    # Read quote by quote in every way there is, 24 characters took seconds, and 40 for ever.
    text = f"test('{'caps' * 6}' + amount, () {{\n  HERE();\n}});\n"
    began = time.monotonic()

    assert dart(text) == [""]
    assert time.monotonic() - began < 1


def test_a_dart_group_named_as_it_runs_leaves_the_end_of_the_name():
    text = "group('a', () {\n  group('$b', () {\n    test('c', () => HERE());\n  });\n});\n"

    assert dart(text) == ["c"]


def test_a_dart_method_called_test_declares_none():
    assert dart("pattern.test('HERE');\nmyTest('HERE', () {});\n") == []


def test_a_new_file_and_a_blank_line_name_no_test():
    text = "def test_part():\n    pass\n\n\ndef test_capped():\n    pass\n"

    assert touched.names(Change("t.py", None, text, ranges=((0, 0, 0, 6),)), runners.PYTEST) == []
    assert touched.names(Change("t.py", "", text, ranges=((0, 0, 2, 4),)), runners.PYTEST) == []
