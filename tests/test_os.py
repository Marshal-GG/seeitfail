"""Tests for the optional mutation os field."""

from __future__ import annotations

import json
import pathlib

import pytest

from seeitfail import cli, run, spec


def test_parse_os_in_text_and_json(tmp_path: pathlib.Path) -> None:
    txt = tmp_path / "one.txt"
    txt.write_text("=== m\nfile: a.py\ncmd: pytest\nos: windows, linux\n--- old\na\n--- new\nb\n--- end\n", encoding="utf-8")
    assert spec.load(txt, tmp_path).mutations[0].os == ("windows", "linux")

    js = tmp_path / "one.json"
    js.write_text(json.dumps({"mutations": [{"name": "m", "file": "a.py", "old": "a", "new": "b", "cmd": ["pytest"], "os": ["macos"]}]}), encoding="utf-8")
    assert spec.load(js, tmp_path).mutations[0].os == ("macos",)


def test_invalid_os_names_all_three(tmp_path: pathlib.Path) -> None:
    js = tmp_path / "bad.json"
    js.write_text(json.dumps({"mutations": [{"name": "m", "file": "a.py", "old": "a", "new": "b", "cmd": ["pytest"], "os": "plan9"}]}), encoding="utf-8")
    with pytest.raises(spec.SpecError, match="windows.*linux.*macos"):
        spec.load(js, tmp_path)


def test_run_skips_other_os_without_running(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    js = tmp_path / "s.json"
    js.write_text(json.dumps({"mutations": [{"name": "win only", "file": "a.py", "old": "x = 1", "new": "x = 2", "cmd": ["definitely-not-run"], "os": ["windows"]}]}), encoding="utf-8")
    monkeypatch.setattr(run, "current_os", lambda: "linux")
    verdicts = run.run_spec(spec.load(js, tmp_path), baseline=True)
    assert len(verdicts) == 1
    assert verdicts[0].kind == run.SKIP
    assert "only for windows" in verdicts[0].detail


def test_list_shows_os(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    txt = tmp_path / "one.txt"
    txt.write_text("=== win guard\nfile: a.py\ncmd: pytest\nos: windows\n--- old\na\n--- new\nb\n--- end\n", encoding="utf-8")
    assert cli.main(["list", str(txt), "--root", str(tmp_path)]) == 0
    assert "win guard [os: windows]" in capsys.readouterr().out
