"""Tests for converting specs between JSON and plain text."""

from __future__ import annotations

import json
import pathlib

import pytest

from seeitfail import cli, convert, spec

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
    with pytest.raises(spec.SpecError, match='has marker.*"old"'):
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
    with pytest.raises(spec.SpecError, match='bad note.*"note"'):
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
