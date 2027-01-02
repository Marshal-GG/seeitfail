"""The systems a mutation is for: read from a spec, listed, and left out on the others."""

from __future__ import annotations

import pytest

from seeitfail import cli, run, spec

from support import guarded, mutation, python, write_spec

TEXT = """\
=== win guard
file: guard.txt
cmd: pytest
os: {systems}
--- old
limit = 3
--- new
limit = 4
--- end
"""


@pytest.fixture
def on_linux(monkeypatch):
    monkeypatch.setattr(run, "this_system", lambda: "linux")


@pytest.mark.parametrize(
    ("systems", "read"),
    [
        ("windows", ("windows",)),
        ("windows, linux", ("windows", "linux")),
        ("Linux macOS linux", ("linux", "macos")),
    ],
)
def test_parse_os_in_text_and_json(tmp_path, systems, read):
    text = tmp_path / "one.txt"
    text.write_text(TEXT.format(systems=systems), encoding="utf-8")
    assert spec.load(text, tmp_path).mutations[0].os == read
    written = write_spec(tmp_path / "one.json", mutation(os=read))
    assert spec.load(written, tmp_path).mutations[0].os == read
    alone = write_spec(tmp_path / "alone.json", {**_entry(), "os": "macOS"})
    assert spec.load(alone, tmp_path).mutations[0].os == ("macos",)


@pytest.mark.parametrize("wrong", ["plan9", ["windows", "plan9"], "", [], [3], {"windows": True}])
def test_invalid_os_names_all_three(tmp_path, wrong):
    path = write_spec(tmp_path / "bad.json", {**_entry(), "os": wrong})
    with pytest.raises(spec.SpecError, match="windows, linux, macos"):
        spec.load(path, tmp_path)
    text = tmp_path / "bad.txt"
    text.write_text(TEXT.format(systems=""), encoding="utf-8")
    with pytest.raises(spec.SpecError, match="windows, linux, macos"):
        spec.load(text, tmp_path)


def test_run_skips_other_os_without_running(tmp_path, on_linux):
    root = guarded(tmp_path)
    ran = python("import pathlib; pathlib.Path('ran.txt').write_text('ran')")
    path = write_spec(root / "spec.json", mutation("there", cmd=ran, os=("windows", "macos")))
    (verdict,) = run.run_spec(spec.load(path, root))
    assert str(verdict) == "SKIP there: for Windows and macOS only, and this is Linux"
    assert not (root / "ran.txt").exists()


def test_a_mutation_for_another_system_does_not_fail_the_run(tmp_path, on_linux, capsys):
    root = guarded(tmp_path)
    there, here = mutation("there", os=("windows",)), mutation("here", os=("linux",))
    path = write_spec(root / "spec.json", there, here)
    assert cli.main(["run", str(path), "--root", str(root)]) == 0
    assert capsys.readouterr().out.rstrip().endswith("1 of 1 caught, 1 for another system")

    # A mutation that is for this system, and proved nothing, still does.
    write_spec(path, there, mutation("gone", old="limit = 9", os=("linux",)))
    assert cli.main(["run", str(path), "--root", str(root)]) == 1
    assert capsys.readouterr().out.rstrip().endswith("0 of 1 caught, 1 for another system")


def test_check_reads_a_mutation_for_another_system(tmp_path, on_linux, capsys):
    root = guarded(tmp_path)
    path = write_spec(root / "spec.json", mutation("there", old="limit = 9", os=("windows",)))
    assert cli.main(["check", str(path), "--root", str(root)]) == 1
    assert "STALE there" in capsys.readouterr().out


def test_list_shows_os(tmp_path, capsys):
    path = tmp_path / "one.txt"
    path.write_text(TEXT.format(systems="windows, linux"), encoding="utf-8")
    assert cli.main(["list", str(path), "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "win guard [os: windows, linux]\n"


@pytest.mark.parametrize(
    ("platform", "name"),
    [("win32", "windows"), ("darwin", "macos"), ("linux", "linux"), ("freebsd14", "freebsd14")],
)
def test_this_system_is_named_as_a_spec_names_it(monkeypatch, platform, name):
    monkeypatch.setattr(run.sys, "platform", platform)
    assert run.this_system() == name


def _entry() -> dict[str, object]:
    return {
        "name": "limit",
        "file": "guard.txt",
        "old": "limit = 3",
        "new": "limit = 4",
        "cmd": ["pytest"],
    }
