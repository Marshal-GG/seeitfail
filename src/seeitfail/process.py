"""Running a command: finding it, bounding it, and stopping it with everything it started."""

from __future__ import annotations

import contextlib
import os
import pathlib
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

# What sh and cmd.exe print, and the exit codes they use, when the command
# itself was not found.  Such a run exits non-zero exactly like a failing
# test, so it has to be told apart from one.  The text is read on the first
# line only, which is where a shell says it: a runner that prints it further
# down ran, and the run's own failure is the verdict.
_NOT_FOUND_TEXT = ("is not recognized as an internal or external command", "command not found")
_NOT_FOUND_CODES = (127, 9009)

# The codes a command prints to colour its output.  Coloured (dart test
# --color, pytest --color=yes), a failing test's line no longer holds the
# expected text as written: dart test ends it "\x1b[1m\x1b[31m[E]", and
# "needs approval [E]" would not be found in it.
_COLOUR = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")

_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_NICE = 10


@dataclass(frozen=True)
class Outcome:
    """How a command ended.

    ``code`` is None when the command did not start, or was stopped for
    running too long; ``problem`` then says which.
    """

    code: int | None
    output: str
    seconds: float
    problem: str = ""

    @property
    def summary(self) -> str:
        """The problem, or else the last line of output: enough to say why it failed."""
        if self.problem:
            return self.problem
        lines = [line.strip() for line in self.output.splitlines() if line.strip()]
        return lines[-1][:100] if lines else f"exit code {self.code}"


def run(cmd: str | Sequence[str], cwd: pathlib.Path, *, timeout: float | None = None) -> Outcome:
    """Run [cmd] in [cwd] and wait for it to end, or for [timeout] seconds.

    A string runs in the system shell.  A list runs directly, its first word
    looked up on PATH the way a shell would, so tools that are .bat or .cmd
    files are found on Windows too.
    """
    if not isinstance(cmd, str):
        cmd = list(cmd)
        found = shutil.which(cmd[0])
        if found:
            cmd[0] = found
    # Nothing the command starts may write Python bytecode: a mutation and its
    # restore can happen within the same second and leave the file the same
    # size, and Python would then go on loading the mutated bytecode.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            shell=isinstance(cmd, str),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            # A process group of its own, so that a run which hangs can be
            # stopped whole on Linux and macOS.
            start_new_session=True,
        )
    except OSError as exc:
        return Outcome(None, "", 0.0, f"the command did not start: {exc.strerror or exc}")
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        try:
            proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            leftover = f"; process {proc.pid} still holds its output and was left behind"
        else:
            leftover = ""
        return Outcome(
            None,
            "",
            time.monotonic() - started,
            f"still running after {timeout:.0f} s, so it was stopped with everything it "
            f"started{leftover}; a run that hangs has not failed, so make the test fail instead",
        )
    except BaseException:
        kill_tree(proc)
        raise
    output = _COLOUR.sub("", stdout + stderr)
    seconds = time.monotonic() - started
    first = next((line.strip() for line in output.splitlines() if line.strip()), "")
    if proc.returncode in _NOT_FOUND_CODES or any(text in first for text in _NOT_FOUND_TEXT):
        return Outcome(None, output, seconds, f"the command did not start: {first[:100]}")
    return Outcome(proc.returncode, output, seconds)


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop [proc] and every process it started.

    Stopping the runner alone is not enough: test runners often start
    processes of their own, such as a VM or a browser, which would go on
    running and holding memory and files.
    """
    if os.name == "nt":
        result = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False
        )
        if result.returncode != 0:
            # taskkill also fails when the process has just ended; kill() is then harmless.
            proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        # The group could not be signalled; the runner itself still can be.
        proc.kill()


def lower_priority() -> None:
    """Lower this process's priority; everything it starts inherits the lower priority.

    A run of many mutations keeps every core busy for a long time, on a
    machine someone may be working at.
    """
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # A HANDLE is pointer-sized; left as ctypes' default int, the current
        # process's handle would arrive truncated and the call would refuse it.
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        if not kernel32.SetPriorityClass(
            kernel32.GetCurrentProcess(), _BELOW_NORMAL_PRIORITY_CLASS
        ):
            raise OSError("could not lower the priority of this process")
    else:
        os.nice(_NICE)


@contextlib.contextmanager
def interrupted_by_sigterm() -> Iterator[None]:
    """Treat SIGTERM like Ctrl+C for the length of the block.

    CI services cancel a job with SIGTERM, which by default ends Python at
    once, skipping the code that puts a mutated file back.  As an interrupt,
    it runs that code first.
    """
    if os.name == "nt" or threading.current_thread() is not threading.main_thread():
        yield
        return

    def interrupt(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
