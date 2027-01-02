"""Reading spec files: every mistake is reported before anything runs."""

from __future__ import annotations

import json
import os
import pathlib

import pytest

from seeitfail import cli, spec
from seeitfail.spec import SpecError

from support import guarded, mutation, write_spec

_GOOD = {"name": "x", "file": "f", "old": "a", "new": "b", "cmd": "t"}


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("not json", "not valid JSON"),
        ("[]", "expected a JSON object"),
        (json.dumps({"mutations": []}), "at least one mutation"),
        (json.dumps({"mutations": [{"name": "x"}]}), 'has no "file"'),
        (json.dumps({"mutations": [{**_GOOD, "old": ""}]}), '"old" in mutation "x" is empty'),
        (json.dumps({"mutations": [{**_GOOD, "new": "a"}]}), "are the same"),
        (json.dumps({"mutations": [_GOOD, {**_GOOD, "old": "c"}]}), "two mutations are named"),
        (json.dumps({"mutations": [{**_GOOD, "expects": ["x"]}]}), 'field "expects"'),
        (json.dumps({"mutation": [_GOOD]}), 'field "mutation"'),
        (json.dumps({"format": 2, "mutations": [_GOOD]}), "reads format 1"),
        (json.dumps({"mutations": [{**_GOOD, "cmd": []}]}), '"cmd" in mutation "x"'),
        (json.dumps({"mutations": [{**_GOOD, "cmd": ["ok", 3]}]}), '"cmd" in mutation "x"'),
        (json.dumps({"mutations": [{**_GOOD, "timeout": 0}]}), '"timeout"'),
        (json.dumps({"mutations": [{**_GOOD, "timeout": "5"}]}), '"timeout"'),
        (json.dumps({"mutations": [{**_GOOD, "expect": [""]}]}), '"expect"'),
        (json.dumps({"mutations": [{**_GOOD, "name": 5}]}), '"name" in mutation #1'),
    ],
    ids=[
        "not-json",
        "not-an-object",
        "no-mutations",
        "missing-field",
        "empty-old",
        "nothing-changes",
        "duplicate-name",
        "unknown-field",
        "unknown-spec-field",
        "newer-format",
        "empty-command",
        "command-not-text",
        "zero-timeout",
        "timeout-not-number",
        "empty-expect",
        "name-not-text",
    ],
)
def test_an_unusable_spec_is_refused(tmp_path, text, complaint):
    path = tmp_path / "spec.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SpecError, match=complaint):
        spec.load(path, tmp_path)
    assert cli.main(["run", str(path), "--root", str(tmp_path)]) == 2


def test_a_good_spec_reads_every_field(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text(
        json.dumps(
            {
                "format": 1,
                "about": "the limits",
                "root": "app",
                "junit": "reports/*.xml",
                "mutations": [
                    {
                        **_GOOD,
                        "cmd": ["pytest", "-q"],
                        "expect": "FAILED tests/test_x.py::test_y",
                        "cwd": "backend",
                        "timeout": 30,
                        "note": "why this matters",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = spec.load(path, tmp_path)
    [only] = loaded.mutations
    assert loaded.root == (tmp_path / "app").resolve()
    assert loaded.about == "the limits"
    assert only.cmd == ("pytest", "-q")
    assert only.expect == ("FAILED tests/test_x.py::test_y",)
    assert (only.cwd, only.timeout, only.junit, only.note) == (
        "backend",
        30.0,
        "reports/*.xml",
        "why this matters",
    )


def test_paths_start_at_the_top_of_the_git_repository(tmp_path, monkeypatch):
    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    (project / "specs" / "deep").mkdir(parents=True)
    path = project / "specs" / "deep" / "spec.json"
    write_spec(path, mutation())
    monkeypatch.chdir(tmp_path)
    assert spec.load(path).root == project.resolve()


def test_outside_git_paths_start_at_the_current_folder(tmp_path, monkeypatch):
    if any((parent / ".git").exists() for parent in tmp_path.resolve().parents):
        pytest.skip("the temporary folder is inside a git repository")
    path = write_spec(tmp_path / "spec.json", mutation())
    monkeypatch.chdir(tmp_path)
    assert spec.load(path).root == tmp_path.resolve()


def test_specs_are_found_by_file_folder_and_pattern(tmp_path, monkeypatch):
    folder = tmp_path / "seeitfail"
    (folder / "more").mkdir(parents=True)
    a = write_spec(folder / "a.json", mutation())
    b = write_spec(folder / "more" / "b.json", mutation())
    monkeypatch.chdir(tmp_path)

    def names(found: list[pathlib.Path]) -> list[str]:
        return [p.name for p in found]

    assert names(spec.find([], tmp_path)) == ["a.json", "b.json"]
    assert names(spec.find([str(folder / "more")], tmp_path)) == ["b.json"]
    assert names(spec.find(["seeitfail/*.json"], tmp_path)) == ["a.json"]
    assert names(spec.find(["seeitfail/**/*.json", str(a), str(b)], tmp_path)) == [
        "a.json",
        "b.json",
    ]
    with pytest.raises(SpecError, match="no spec file matches"):
        spec.find(["nothing/*.json"], tmp_path)


def test_without_specs_or_a_seeitfail_folder_there_is_nothing_to_do(tmp_path):
    with pytest.raises(SpecError, match="no seeitfail folder"):
        spec.find([], tmp_path)


def test_check_with_no_arguments_reads_the_seeitfail_folder(tmp_path, monkeypatch, capsys):
    root = guarded(tmp_path)
    (root / ".git").mkdir()
    (root / "seeitfail").mkdir()
    write_spec(root / "seeitfail" / "limits.json", mutation())
    monkeypatch.chdir(root / "seeitfail")
    assert cli.main(["check"]) == 0
    assert "1 of 1 mutation up to date" in capsys.readouterr().out
    assert cli.main(["list", "--root", str(root)]) == 0


def test_spec_paths_are_shown_from_the_current_folder(tmp_path, monkeypatch, capsys):
    root = guarded(tmp_path)
    (root / "seeitfail").mkdir()
    write_spec(root / "seeitfail" / "a.json", mutation("first"))
    write_spec(root / "seeitfail" / "b.json", mutation("second"))
    monkeypatch.chdir(root)
    assert cli.main(["list", "--root", str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "seeitfail/a.json",
        "  first",
        "seeitfail/b.json",
        "  second",
    ]


def test_a_relative_root_in_a_spec_is_below_the_project_root(tmp_path):
    (tmp_path / "app").mkdir()
    path = write_spec(tmp_path / "spec.json", mutation(), root="app")
    assert os.path.samefile(spec.load(path, tmp_path).root, tmp_path / "app")


def test_a_spec_in_another_encoding_is_refused(tmp_path, capsys):
    # What Windows PowerShell 5 writes when a command's output goes to a file.
    path = tmp_path / "wide.txt"
    path.write_bytes("=== a\n".encode("utf-16"))
    assert cli.main(["check", str(path)]) == 2
    assert "is not UTF-8 text" in capsys.readouterr().err
