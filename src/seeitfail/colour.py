"""Colour for the words that matter, when the output is a terminal that shows it.

A verdict's word is coloured as test runners colour theirs: CAUGHT green,
MISSED and UNRESTORED red, WRONG REASON, SKIP and STALE yellow.  So is the
count at the end: green when everything was caught or up to date, red when
anything was not.  Output sent to a file or another program stays plain,
unless FORCE_COLOR asks for colour anyway; NO_COLOR, TERM=dumb, or
FORCE_COLOR=0, always keeps it plain (no-color.org, force-color.org).
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TextIO

GREEN = "32"
RED = "1;31"
YELLOW = "33"

# The colour of each word a line of output can start with.
_WORDS = {
    "CAUGHT": GREEN,
    "MISSED": RED,
    "UNRESTORED": RED,
    "WRONG REASON": YELLOW,
    "SKIP": YELLOW,
    "STALE": YELLOW,
}

# The console mode that makes a Windows console read colour codes instead of
# printing them as text.
_VIRTUAL_TERMINAL = 0x0004


@dataclass(frozen=True)
class Palette:
    """Colours output, or leaves it as it is when [on] is false."""

    on: bool

    def line(self, text: str) -> str:
        """[text] with the verdict word it starts with in that word's colour."""
        if not self.on:
            return text
        for word, code in _WORDS.items():
            if text == word or text.startswith((word + " ", word + ":")):
                return _paint(word, code) + text[len(word) :]
        return text

    def count(self, text: str, good: bool) -> str:
        """[text], a closing count, green when [good] and red when not."""
        if not self.on:
            return text
        return _paint(text, GREEN if good else RED)


def for_stream(
    stream: TextIO,
    environ: Mapping[str, str] = os.environ,
    windows: bool = sys.platform == "win32",
) -> Palette:
    """The palette for writing to [stream]."""
    return Palette(enabled(stream, environ, windows))


def enabled(
    stream: TextIO,
    environ: Mapping[str, str] = os.environ,
    windows: bool = sys.platform == "win32",
) -> bool:
    """Whether [stream] should be written in colour."""
    if environ.get("NO_COLOR"):
        return False
    if environ.get("FORCE_COLOR", "").strip() == "0":
        return False
    if environ.get("FORCE_COLOR"):
        return True
    if environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    if not (isatty and isatty()):
        return False
    return not windows or _windows_console_ready(stream)


def _windows_console_ready(stream: TextIO) -> bool:
    """Ask the Windows console behind [stream] to read colour codes; whether it will."""
    try:
        kernel32, handle = _console(stream)
    except (AttributeError, ImportError, OSError, ValueError):
        # Not a console after all: plain output, rather than codes shown as text.
        return False
    mode = ctypes.c_ulong()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    if mode.value & _VIRTUAL_TERMINAL:
        return True
    return bool(kernel32.SetConsoleMode(handle, mode.value | _VIRTUAL_TERMINAL))


def _console(stream: TextIO) -> tuple[Any, int]:
    """Windows' console functions and the handle of [stream]."""
    import msvcrt

    return ctypes.windll.kernel32, msvcrt.get_osfhandle(stream.fileno())  # type: ignore[attr-defined]


def _paint(text: str, code: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m"
