"""The command line: several specs at once, the summary, and the exit status."""

from __future__ import annotations

import html

import pytest

from seeitfail import __version__, cli, run
from seeitfail.spec import Spec

from support import guarded, mutation, write_spec


def test_several_specs_are_run_and_summed_up(tmp_path, capsys):
    root = guarded(tmp_path)
    caught = write_spec(root / "a.json", mutation("limit"))
    missed = write_spec(root / "b.json", mutation("other", "other = 1", "other = 2"))

    assert cli.main(["run", str(caught), str(missed), "--root", str(root)]) == 1

    out = capsys.readouterr().out
    assert "  CAUGHT limit" in out
    assert "  MISSED other" in out
    assert "a.json  1 of 1 caught" in out
    assert "b.json  0 of 1 caught\n    MISSED other" in out
    assert out.rstrip().endswith("1 of 2 caught")


def test_run_appends_github_step_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    root = guarded(tmp_path)
    caught = write_spec(root / "a.json", mutation("limit"))
    missed = write_spec(root / "b.json", mutation("other", "other = 1", "other = 2"))
    summary = root / "summary.md"
    summary.write_text("Previous summary", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert cli.main(["run", str(caught), str(missed), "--root", str(root)]) == 1
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("Previous summary\n\n")
    assert "| Spec | Mutation | Verdict | Reason |" in text
    assert "| b&#46;json | other | MISSED |  |" in text
    assert "a&#46;json" not in text
    assert "\x1b" not in text
    assert text.rstrip().endswith("1 of 2 caught")
    assert "1 of 2 caught" in capsys.readouterr().out


def test_caught_run_writes_only_the_count_and_check_does_not_append(tmp_path, monkeypatch):
    root = guarded(tmp_path)
    path = write_spec(root / "caught.json", mutation("limit"))
    summary = root / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert cli.main(["run", str(path), "--root", str(root)]) == 0
    text = summary.read_text(encoding="utf-8")
    assert text.strip() == "1 of 1 caught"
    assert cli.main(["check", str(path), "--root", str(root)]) == 0
    assert summary.read_text(encoding="utf-8") == text
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    assert cli.main(["run", str(path), "--root", str(root)]) == 0
    assert summary.read_text(encoding="utf-8") == text


def test_step_summary_keeps_names_and_reasons_in_their_cells(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    one = Spec(tmp_path / "spec name.json", tmp_path, ())
    name = "a | `b` <tag> [label](url)"
    reason = "first\nsecond | `code` <x> & \x1b[31m"
    results = [
        (
            one,
            [
                run.Verdict(run.CAUGHT, "caught"),
                run.Verdict(run.WRONG_REASON, name, reason),
                run.Verdict(run.SKIP, "for Windows", "for another system", elsewhere=True),
            ],
        )
    ]
    text = cli._run_summary(results)
    lines = text.strip().splitlines()
    row = lines[2]
    assert row.count("|") == 5
    assert [html.unescape(cell.strip()) for cell in row.split("|")[1:-1]] == [
        "spec name.json",
        name,
        run.WRONG_REASON,
        "first second | `code` <x> &  [31m",
    ]
    assert "`" not in row and "<" not in row and "\x1b" not in row
    assert "caught | CAUGHT" not in text
    assert lines[-1] == "1 of 2 caught, 1 for another system"


def test_unwritable_step_summary_does_not_change_run_result(tmp_path, monkeypatch, capsys):
    root = guarded(tmp_path)
    path = write_spec(root / "caught.json", mutation("limit"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(root))

    assert cli.main(["run", str(path), "--root", str(root)]) == 0
    assert "cannot write GitHub step summary" in capsys.readouterr().err


def test_run_colours_its_verdicts_when_asked(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    root = guarded(tmp_path)
    path = write_spec(
        root / "a.json", mutation("limit"), mutation("other", "other = 1", "other = 2")
    )

    assert cli.main(["run", str(path), "--root", str(root)]) == 1

    out = capsys.readouterr().out
    assert "\x1b[32mCAUGHT\x1b[0m limit" in out
    assert "\x1b[1;31mMISSED\x1b[0m other" in out
    assert out.rstrip().endswith("\x1b[1;31m1 of 2 caught\x1b[0m")


def test_run_output_that_is_not_a_terminal_stays_plain(tmp_path, capsys):
    root = guarded(tmp_path)
    path = write_spec(root / "a.json", mutation("limit"))

    assert cli.main(["run", str(path), "--root", str(root)]) == 0

    assert "\x1b[" not in capsys.readouterr().out


def test_check_colours_a_stale_mutation_when_asked(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    root = guarded(tmp_path)
    path = write_spec(root / "a.json", mutation("gone", "not in the file", "x"))

    assert cli.main(["check", str(path), "--root", str(root)]) == 1

    out = capsys.readouterr().out
    assert "\x1b[33mSTALE\x1b[0m gone" in out
    assert "\x1b[1;31m0 of 1 mutation up to date\x1b[0m" in out


def test_only_runs_the_mutations_it_names(tmp_path, capsys):
    root = guarded(tmp_path)
    path = write_spec(
        root / "a.json", mutation("limit"), mutation("other", "other = 1", "other = 2")
    )
    assert cli.main(["run", str(path), "--root", str(root), "--only", "lim"]) == 0
    assert "1 of 1 caught" in capsys.readouterr().out
    assert cli.main(["run", str(path), "--root", str(root), "--only", "nothing"]) == 2
    assert 'no mutation\'s name contains "nothing"' in capsys.readouterr().err


def test_list_prints_the_names(tmp_path, capsys):
    path = write_spec(tmp_path / "a.json", mutation("first"), mutation("second", "other = 1", "x"))
    assert cli.main(["list", str(path), "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines() == ["first", "second"]


def test_check_lists_only_the_stale_mutations_unless_asked(tmp_path, capsys):
    root = guarded(tmp_path)
    path = write_spec(root / "a.json", mutation("fresh"), mutation("stale", "limit = 9", "x"))
    assert cli.main(["check", str(path), "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert 'STALE stale: the "old" text is not in guard.txt' in out
    assert "ok fresh" not in out
    assert "1 of 2 mutations up to date" in out
    cli.main(["check", str(path), "--root", str(root), "--verbose"])
    assert "ok fresh" in capsys.readouterr().out


def test_a_missing_spec_is_an_error_not_a_pass(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path / "missing.json"), "--root", str(tmp_path)]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_the_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"seeitfail {__version__}"


def test_a_command_is_required(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])
    assert exit_info.value.code == 2
