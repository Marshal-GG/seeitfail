"""Tests for converting specs between JSON and plain text."""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import subprocess
import sys

import pytest

from seeitfail import cli, convert, spec

from support import mutation, write_spec

REPO = pathlib.Path(__file__).resolve().parent.parent


def _all_repo_specs() -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    for folder in (REPO / "seeitfail", REPO / "examples"):
        found.extend(sorted(folder.rglob("*.txt")))
        found.extend(sorted(folder.rglob("*.json")))
    return found


@pytest.mark.parametrize("path", _all_repo_specs(), ids=lambda p: p.relative_to(REPO).as_posix())
def test_round_trip_repo_specs(path: pathlib.Path, tmp_path: pathlib.Path) -> None:
    original = spec.load(path, REPO)
    try:
        target_suffix, converted = convert.convert_spec(path, root=REPO)
    except spec.SpecError as exc:
        # Text format genuinely cannot hold a marker line or multiline field.
        assert "cannot represent" in str(exc)
        return
    out = tmp_path / f"converted{target_suffix}"
    out.write_text(converted, encoding="utf-8", newline="")
    again = spec.load(out, original.root)
    assert again.mutations == original.mutations
    assert again.about == original.about

    back_suffix, back_text = convert.convert_spec(out, root=original.root)
    assert back_suffix == path.suffix.lower()
    back = tmp_path / f"back{back_suffix}"
    back.write_text(back_text, encoding="utf-8", newline="")
    round_tripped = spec.load(back, original.root)
    assert round_tripped.mutations == original.mutations
    assert round_tripped.about == original.about


def test_quotes_blank_lines_indentation_and_shell_vs_cmd(tmp_path: pathlib.Path) -> None:
    data = {
        "about": 'Checks "quoted" code and formatting.',
        "mutations": [
            {
                "name": "list cmd with quotes and blanks",
                "file": "app.py",
                "old": 'def f():\n    x = "a"\n\n    return x',
                "new": "def f():\n    x = 'b'\n\n    return x",
                "cmd": ["pytest", "-k", "test f"],
                "expect": ["FAILED app.py::test_f"],
                "note": "Keeps indentation.",
            },
            {
                "name": "shell cmd",
                "file": "app.py",
                "old": "return True",
                "new": "return False",
                "cmd": "pytest -q && echo done",
            },
        ],
    }
    src = tmp_path / "spec.json"
    src.write_text(json.dumps(data, indent=2), encoding="utf-8")

    suffix, text = convert.convert_spec(src, root=tmp_path)
    assert suffix == ".txt"
    assert "cmd: pytest -k 'test f'" in text
    assert "shell: pytest -q && echo done" in text

    txt_file = tmp_path / "spec.txt"
    txt_file.write_text(text, encoding="utf-8", newline="")
    assert spec.load(txt_file, tmp_path).mutations == spec.load(src, tmp_path).mutations


def test_refuses_marker_in_old_or_new(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "marker.json"
    src.write_text(
        json.dumps(
            {
                "mutations": [
                    {
                        "name": "has marker",
                        "file": "a.py",
                        "old": "line 1\n--- end\nline 2",
                        "new": "line 1",
                        "cmd": ["pytest"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(spec.SpecError, match=r'has marker.*"old"'):
        convert.convert_spec(src, root=tmp_path)


def test_refuses_newline_in_single_line_field(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "nl.json"
    src.write_text(
        json.dumps(
            {
                "mutations": [
                    {
                        "name": "bad note",
                        "file": "a.py",
                        "old": "a",
                        "new": "b",
                        "cmd": ["pytest"],
                        "note": "line 1\nline 2",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(spec.SpecError, match=r'bad note.*"note"'):
        convert.convert_spec(src, root=tmp_path)


def test_cli_stdout_and_out_preserves_original(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "one.json"
    original_text = json.dumps(
        {
            "about": "demo",
            "mutations": [
                {
                    "name": "flip",
                    "file": "a.py",
                    "old": "x = 1",
                    "new": "x = 2",
                    "cmd": ["pytest"],
                }
            ],
        }
    )
    src.write_text(original_text, encoding="utf-8")

    assert cli.main(["convert", str(src), "--root", str(tmp_path)]) == 0
    stdout = capsys.readouterr().out
    assert "=== flip" in stdout
    assert src.read_text(encoding="utf-8") == original_text

    out = tmp_path / "one.txt"
    assert cli.main(["convert", str(src), "--out", str(out), "--root", str(tmp_path)]) == 0
    assert out.read_text(encoding="utf-8") == stdout
    assert src.read_text(encoding="utf-8") == original_text
    assert cli.main(["convert", str(src), "--out", str(src)]) == 2


def test_every_field_of_a_spec_is_kept(tmp_path: pathlib.Path) -> None:
    full = {
        "format": 1,
        "about": "Refunds: who may make one.",
        "root": "backend",
        "junit": "reports/*.xml",
        "mutations": [
            {
                "name": "every field",
                "file": "refunds.py",
                "old": "if not approved:\n    raise\n",
                "new": "if False:\n    raise\n",
                "cmd": ["C:\\tools\\run.exe", "it's", 'say "hi"', "two words"],
                "expect": ["● refund \u203a needs approval", "not ok"],
                "cwd": "tests",
                "timeout": 2.5,
                "junit": "own/*.xml",
                "note": "# is no comment here",
                "os": ["linux", "macos"],
            },
            {
                "name": "the others",
                "file": "a.py",
                "old": "a",
                "new": "",
                "cmd": "make",
                "os": "macos",
            },
        ],
    }
    source = tmp_path / "full.json"
    source.write_text(json.dumps(full), encoding="utf-8")
    original = spec.load(source, tmp_path)
    plain = spec.Mutation(name="", file="", old="", new="", cmd="")
    left_out = [
        field.name
        for field in dataclasses.fields(plain)
        if getattr(original.mutations[0], field.name) == getattr(plain, field.name)
    ]
    assert not left_out, f"give the spec above a value for {left_out}"

    _, text = convert.convert_spec(source, root=tmp_path)
    (tmp_path / "full.txt").write_text(text, encoding="utf-8")
    _, back = convert.convert_spec(tmp_path / "full.txt", root=tmp_path)
    (tmp_path / "back.json").write_text(back, encoding="utf-8")
    for written in ("full.txt", "back.json"):
        again = spec.load(tmp_path / written, tmp_path)
        assert dataclasses.replace(again, path=source) == original, written


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"expect": [" a space before it"]}, r'mutation "limit", field "expect"'),
        ({"old": "a\x0cb"}, r'mutation "limit", field "old"'),
        ({"timeout": 1e-7}, r'"timeout" in mutation "limit"'),
    ],
)
def test_refuses_what_would_read_back_as_something_else(tmp_path, fields, named) -> None:
    entry = {"name": "limit", "file": "a.py", "old": "a", "new": "b", "cmd": ["pytest"], **fields}
    path = write_spec(tmp_path / "odd.json", entry)
    with pytest.raises(spec.SpecError, match=named):
        convert.convert_spec(path, root=tmp_path)
    path = write_spec(tmp_path / "about.json", mutation(), about=" a space before it")
    with pytest.raises(spec.SpecError, match=r'the spec, field "about"'):
        convert.convert_spec(path, root=tmp_path)


def test_out_is_a_new_file_of_the_other_format(tmp_path, capsys) -> None:
    source = write_spec(tmp_path / "one.json", mutation(cmd=("pytest",)))
    kept = tmp_path / "kept.txt"
    kept.write_text("reviewed\n", encoding="utf-8")
    assert cli.main(["convert", str(source), "--out", str(kept)]) == 2
    assert kept.read_text(encoding="utf-8") == "reviewed\n"
    assert cli.main(["convert", str(source), "--out", str(tmp_path / "two.json")]) == 2
    assert not (tmp_path / "two.json").exists()
    assert "converts to a .txt file" in capsys.readouterr().err

    assert cli.main(["convert", str(source), "--out", str(tmp_path / "new" / "one.txt")]) == 0
    assert "1 mutation written to" in capsys.readouterr().out
    assert spec.load(tmp_path / "new" / "one.txt", tmp_path).mutations


def test_comments_that_json_cannot_hold_are_told(tmp_path, capsys) -> None:
    source = tmp_path / "one.txt"
    source.write_text(
        "# Why these matter.\n=== flip\nfile: a.py\ncmd: pytest\n  # The cap is next.\n"
        "--- old\n# code, not a comment\n--- new\n# code too\n--- end\n",
        encoding="utf-8",
    )
    assert cli.main(["convert", str(source)]) == 0
    printed = capsys.readouterr()
    assert json.loads(printed.out)["mutations"][0]["old"] == "# code, not a comment"
    assert printed.err == "seeitfail: JSON has no comments: 2 comment lines left out\n"


def test_a_spec_sent_to_a_file_is_the_one_out_writes(tmp_path) -> None:
    # Windows gives a program whose output goes to a file the characters of its console.
    source = write_spec(tmp_path / "one.json", mutation(expect=("● refund \u203a needs approval",)))
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    command = [sys.executable, "-m", "seeitfail", "convert", str(source)]
    printed = subprocess.run(command, env=env, capture_output=True, check=True).stdout
    assert cli.main(["convert", str(source), "--out", str(tmp_path / "one.txt")]) == 0
    assert printed == (tmp_path / "one.txt").read_bytes()
    assert "● refund \u203a needs approval".encode() in printed
