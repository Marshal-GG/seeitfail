from __future__ import annotations

import io

import pytest

from seeitfail import colour


class Terminal(io.StringIO):
    """A stream that says it is a terminal."""

    def isatty(self) -> bool:
        return True


class Console:
    """Windows' console functions, answering as a console whose mode is [mode]."""

    def __init__(self, mode: int, *, is_console: bool = True, accepts: bool = True) -> None:
        self.mode = mode
        self.is_console = is_console
        self.accepts = accepts
        self.asked: list[int] = []

    def GetConsoleMode(self, handle: int, mode: object) -> int:
        if not self.is_console:
            return 0
        mode._obj.value = self.mode  # type: ignore[attr-defined]
        return 1

    def SetConsoleMode(self, handle: int, mode: int) -> int:
        self.asked.append(mode)
        return 1 if self.accepts else 0


def windows_with(monkeypatch: pytest.MonkeyPatch, console: Console) -> None:
    monkeypatch.setattr(colour, "_console", lambda stream: (console, 7))


def test_a_terminal_gets_colour():
    assert colour.enabled(Terminal(), {}, windows=False)


def test_output_that_is_not_a_terminal_stays_plain():
    assert not colour.enabled(io.StringIO(), {}, windows=False)


def test_no_color_keeps_a_terminal_plain():
    assert not colour.enabled(Terminal(), {"NO_COLOR": "1"}, windows=False)


def test_force_color_colours_output_that_is_not_a_terminal():
    assert colour.enabled(io.StringIO(), {"FORCE_COLOR": "1"}, windows=False)


def test_force_color_zero_keeps_a_terminal_plain():
    assert not colour.enabled(Terminal(), {"FORCE_COLOR": "0"}, windows=False)


def test_no_color_wins_over_force_color():
    assert not colour.enabled(Terminal(), {"NO_COLOR": "1", "FORCE_COLOR": "1"}, windows=False)


def test_a_dumb_terminal_stays_plain():
    assert not colour.enabled(Terminal(), {"TERM": "dumb"}, windows=False)


def test_a_windows_console_is_asked_for_colour(monkeypatch):
    console = Console(mode=0x0003)
    windows_with(monkeypatch, console)
    assert colour.enabled(Terminal(), {}, windows=True)
    assert console.asked == [0x0003 | 0x0004]


def test_a_windows_console_already_reading_colour_is_left_alone(monkeypatch):
    console = Console(mode=0x0007)
    windows_with(monkeypatch, console)
    assert colour.enabled(Terminal(), {}, windows=True)
    assert console.asked == []


def test_a_windows_console_that_refuses_stays_plain(monkeypatch):
    windows_with(monkeypatch, Console(mode=0x0003, accepts=False))
    assert not colour.enabled(Terminal(), {}, windows=True)


def test_a_windows_stream_that_is_not_a_console_stays_plain(monkeypatch):
    windows_with(monkeypatch, Console(mode=0x0003, is_console=False))
    assert not colour.enabled(Terminal(), {}, windows=True)


def test_a_windows_stream_without_a_handle_stays_plain(monkeypatch):
    def no_handle(stream):
        raise OSError("not a console")

    monkeypatch.setattr(colour, "_console", no_handle)
    assert not colour.enabled(Terminal(), {}, windows=True)


def test_each_verdict_word_gets_its_colour():
    paint = colour.Palette(on=True)
    assert paint.line("CAUGHT a guard: FAILED x") == "\x1b[32mCAUGHT\x1b[0m a guard: FAILED x"
    assert paint.line("MISSED a guard") == "\x1b[1;31mMISSED\x1b[0m a guard"
    assert paint.line("UNRESTORED `cmd`: fails") == "\x1b[1;31mUNRESTORED\x1b[0m `cmd`: fails"
    assert paint.line("WRONG REASON a guard: x") == "\x1b[33mWRONG REASON\x1b[0m a guard: x"
    assert paint.line("SKIP a guard: x") == "\x1b[33mSKIP\x1b[0m a guard: x"
    assert paint.line("STALE a guard: x") == "\x1b[33mSTALE\x1b[0m a guard: x"


def test_only_a_verdict_word_at_the_start_is_coloured():
    paint = colour.Palette(on=True)
    assert paint.line("restored: `pytest` passes again") == "restored: `pytest` passes again"
    assert paint.line("CAUGHTING is not a verdict") == "CAUGHTING is not a verdict"


def test_the_count_is_green_only_when_everything_was_caught():
    paint = colour.Palette(on=True)
    assert paint.count("3 of 3 caught", good=True) == "\x1b[32m3 of 3 caught\x1b[0m"
    assert paint.count("2 of 3 caught", good=False) == "\x1b[1;31m2 of 3 caught\x1b[0m"


def test_a_palette_that_is_off_changes_nothing():
    paint = colour.Palette(on=False)
    assert paint.line("MISSED a guard") == "MISSED a guard"
    assert paint.count("2 of 3 caught", good=False) == "2 of 3 caught"
