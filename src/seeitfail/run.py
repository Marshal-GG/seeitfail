"""Running mutations: a clean run first, then each mutation in turn, then the restored code."""

from __future__ import annotations

import pathlib
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from seeitfail import edit, process, runners
from seeitfail.spec import SYSTEMS, Mutation, Spec

CAUGHT = "CAUGHT"
MISSED = "MISSED"
WRONG_REASON = "WRONG REASON"
SKIP = "SKIP"
UNRESTORED = "UNRESTORED"

# A mutated run may take this many times as long as the clean run of the same
# command, and at least this many seconds, before it counts as a hang.
HANG_FACTOR = 5
HANG_FLOOR = 300.0


@dataclass(frozen=True)
class Verdict:
    """What one mutation came to."""

    kind: str
    name: str
    detail: str = ""
    failures: tuple[str, ...] = ()
    """The failing tests a CAUGHT run named."""
    elsewhere: bool = False
    """Whether the mutation is for another system, so that leaving it out is no failure."""

    def __str__(self) -> str:
        return f"{self.kind} {self.name}" + (f": {self.detail}" if self.detail else "")


def this_system() -> str:
    """This system as a mutation's ``os`` names it, or as Python does when it is none of those."""
    return {"win32": "windows", "cygwin": "windows", "darwin": "macos"}.get(
        sys.platform, sys.platform
    )


def hang_limit(clean_seconds: float | None) -> float | None:
    """How long a mutated run may take, from how long its clean run took."""
    if clean_seconds is None:
        return None
    return max(HANG_FLOOR, HANG_FACTOR * clean_seconds)


def run_one(mutation: Mutation, root: pathlib.Path, *, timeout: float | None = None) -> Verdict:
    """Apply [mutation], run its command, put the file back, and judge the run.

    [timeout] bounds the run unless the mutation sets its own.
    """
    ran = against(mutation, root, timeout=timeout)
    if isinstance(ran, str):
        return Verdict(SKIP, mutation.name, ran)
    outcome, started = ran
    return judge(mutation, root, outcome, started)


def against(
    mutation: Mutation, root: pathlib.Path, *, timeout: float | None = None
) -> tuple[process.Outcome, float] | str:
    """Run [mutation]'s command against its break, and put the file back.

    How the run ended and when it began, or why the break could not be made.
    """
    path = root / mutation.file
    if not path.is_file():
        return f"file not found: {mutation.file}"
    original = path.read_bytes()
    changed, why = edit.mutated(original, mutation.old, mutation.new, mutation.file)
    if changed is None:
        return why
    started = time.time()
    written = False
    try:
        with edit.applied(path, original, changed):
            written = True
            outcome = process.run(
                mutation.cmd, root / mutation.cwd, timeout=mutation.timeout or timeout
            )
    except OSError as exc:
        if written:
            raise  # the file was changed and is back, so what failed is something else
        # The file, or the temp folder that keeps its copy, cannot be written.
        return f"{mutation.file} could not be changed: {exc.strerror or exc}"
    return outcome, started


def judge(
    mutation: Mutation, root: pathlib.Path, outcome: process.Outcome, started: float
) -> Verdict:
    """The verdict on a mutated run that began at [started] and ended as [outcome]."""
    name = mutation.name
    if outcome.code is None:
        return Verdict(SKIP, name, outcome.problem)
    runner = runners.kind(mutation.cmd)
    compile_error = runners.compile_error(runner, outcome.output)
    reports = mutation.junit or runners.DEFAULT_REPORTS.get(runner)
    if reports:
        failures = runners.junit_failures(reports, root / mutation.cwd, started)
        if outcome.code != 0 and not compile_error:
            if failures is None:
                return Verdict(
                    SKIP, name, "no JUnit report was written: the run failed before its tests"
                )
            if not failures:
                return Verdict(
                    SKIP, name, "the run failed, but its JUnit reports show no failing test"
                )
        failures = failures or []
    else:
        failures = runners.failing_tests(runner, outcome.output)
    if outcome.code == 0:
        return Verdict(MISSED, name)
    missing = runners.missing_expectations(mutation.expect, outcome.output)
    if missing:
        shown = ", ".join(f'"{text}"' for text in missing)
        return Verdict(WRONG_REASON, name, f"the run failed, but its output does not show {shown}")
    if compile_error and not failures:
        return Verdict(CAUGHT, name, "by a compile error, not by a failing test")
    shown = " | ".join(sorted({line[:90] for line in failures}))
    return Verdict(CAUGHT, name, shown, tuple(failures))


def run_spec(
    spec: Spec,
    *,
    baseline: bool = True,
    fail_fast: bool = False,
    report: Callable[[str], None] | None = None,
) -> list[Verdict]:
    """Run every mutation in [spec] and return the verdicts.

    With [fail_fast], stop after the first MISSED verdict, then restore as usual.
    One for another system (its ``os``) is left out, and its command not run.
    Each distinct command first runs once with nothing changed, and must
    pass: a command that already fails would make every mutation of it look
    caught.  Afterwards each command that ran a mutation, unless it is a
    runner that keeps nothing it built (``runners.restore_run_needed``), runs
    once more on the restored code, which rebuilds anything it builds and
    proves the restore; a failure there is reported UNRESTORED.  [report]
    receives each line of progress as it happens.
    """
    say = report or (lambda line: None)
    clean: dict[tuple[str, str | tuple[str, ...]], str] = {}
    took: dict[tuple[str, str | tuple[str, ...]], float] = {}
    ran: dict[tuple[str, str | tuple[str, ...]], Mutation] = {}
    verdicts: list[Verdict] = []
    here = this_system()
    for mutation in spec.mutations:
        if mutation.os and here not in mutation.os:
            only = " and ".join(SYSTEMS[name] for name in mutation.os)
            said = f"for {only} only, and this is {SYSTEMS.get(here, here)}"
            verdict = Verdict(SKIP, mutation.name, said, elsewhere=True)
            verdicts.append(verdict)
            say(str(verdict))
            continue
        key = (mutation.cwd, mutation.cmd)
        if baseline and key not in clean:
            outcome = process.run(mutation.cmd, spec.root / mutation.cwd, timeout=mutation.timeout)
            took[key] = outcome.seconds
            clean[key] = "" if outcome.code == 0 else runners.why(mutation.cmd, outcome)
        if baseline and clean[key]:
            verdict = Verdict(
                SKIP, mutation.name, f"the command fails even without the mutation: {clean[key]}"
            )
        else:
            verdict = run_one(mutation, spec.root, timeout=hang_limit(took.get(key)))
            if verdict.kind != SKIP:
                ran[key] = mutation
        verdicts.append(verdict)
        say(str(verdict))
        if fail_fast and verdict.kind == MISSED:
            break
    for mutation in ran.values():
        if not runners.restore_run_needed(mutation.cmd):
            continue
        command = _shorten(mutation.command_text)
        outcome = process.run(mutation.cmd, spec.root / mutation.cwd, timeout=mutation.timeout)
        if outcome.code == 0:
            say(f"restored: `{command}` passes again")
            continue
        said = runners.why(mutation.cmd, outcome)
        verdict = Verdict(UNRESTORED, f"`{command}`", f"fails on the restored code: {said}")
        verdicts.append(verdict)
        say(str(verdict))
    return verdicts


def _shorten(text: str, limit: int = 80) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."
