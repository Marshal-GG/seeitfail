"""The ``seeitfail`` command.

Exit status: 0 when every mutation was caught (or, for ``check``, is up to
date), 1 when any was not, 2 when seeitfail could not do its job (a spec it
cannot use, or a file it could not put back), and 130 when interrupted.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import os
import pathlib
import re
import string
import sys
from collections.abc import Sequence

from seeitfail import (
    __version__,
    check,
    colour,
    convert,
    find,
    from_commit,
    process,
    reanchor,
    restore,
    rewrite,
    run,
    runners,
    spec,
    suggest,
    trial,
)
from seeitfail.diff import ChangeError
from seeitfail.edit import RestoreError
from seeitfail.spec import Mutation, Spec, SpecError

# What only a shell understands, as a word of its own.
_SHELL = frozenset({"&&", "||", "|", ";", ">", ">>", "<", "2>&1"})


class UsageError(Exception):
    """The command line asks for something that cannot be done."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line [argv] (by default, this process's) and return the exit status."""
    # Test output is echoed back as it is.  On a console that cannot show one
    # of its characters, printing it would otherwise end the run before the
    # summary is reported.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    try:
        return args.handler(args)
    except (SpecError, UsageError, RestoreError, ChangeError) as exc:
        _error(str(exc))
        return 2
    except KeyboardInterrupt:
        _error("interrupted; every file it changed has been put back")
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seeitfail",
        description="Check that your tests fail when the code breaks.",
    )
    parser.add_argument("--version", action="version", version=f"seeitfail {__version__}")

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--root",
        type=pathlib.Path,
        help="the folder the paths in specs start from (default: the top of the git repository)",
    )
    specs = argparse.ArgumentParser(add_help=False)
    specs.add_argument(
        "specs",
        nargs="*",
        metavar="SPEC",
        help="spec files, folders or patterns (default: the seeitfail folder)",
    )

    commands = parser.add_subparsers(title="commands", metavar="COMMAND", required=True)

    run_command = commands.add_parser(
        "run",
        parents=[specs, shared],
        help="break the code as each spec says, run the tests, and put the code back",
        description=(
            "Break the code as each spec says, one mutation at a time, run the command "
            "that should notice, and put the code back."
        ),
    )
    run_command.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="TEXT",
        help="run only the mutations whose name contains TEXT (may be given more than once)",
    )
    run_command.add_argument(
        "--no-baseline",
        action="store_true",
        help="skip the first run of each command with nothing changed "
        "(only when you have just seen it pass)",
    )
    run_command.add_argument(
        "--low-priority",
        action="store_true",
        help="run at low priority, so the computer stays responsive",
    )
    run_command.set_defaults(handler=_run)

    check_command = commands.add_parser(
        "check",
        parents=[specs, shared],
        help="check that every mutation is up to date with the code; runs nothing",
        description=(
            "Check that every mutation is up to date with the code: its old text is in its "
            "file exactly once, and the tests it expects to fail still exist.  Runs nothing."
        ),
    )
    check_command.add_argument(
        "--verbose", action="store_true", help="list every mutation, not only the stale ones"
    )
    check_command.add_argument(
        "--fix",
        action="store_true",
        help="write each mutation offered for code that moved into its spec, "
        "changing nothing else in the file",
    )
    check_command.set_defaults(handler=_check)

    list_command = commands.add_parser(
        "list", parents=[specs, shared], help="list the mutations in the specs"
    )
    list_command.set_defaults(handler=_list)

    find_command = commands.add_parser(
        "find",
        parents=[shared],
        help="find the mutations that depend on a file, or that run a test file",
        description=(
            "Find the mutations whose old text is in a file, with the line it is on now, "
            "or the mutations whose command runs a test file."
        ),
    )
    find_command.add_argument(
        "file", nargs="?", type=pathlib.Path, help="a file: the mutations anchored in it"
    )
    find_command.add_argument(
        "--lines", metavar="FIRST-LAST", help="only the mutations anchored within these lines"
    )
    find_command.add_argument(
        "--runs",
        type=pathlib.Path,
        metavar="TEST_FILE",
        help="a test file: the mutations whose command runs it",
    )
    find_command.add_argument(
        "--spec",
        action="append",
        default=[],
        dest="specs",
        metavar="SPEC",
        help="the specs to search (default: the seeitfail folder; may be given more than once)",
    )
    find_command.set_defaults(handler=_find)

    from_commit_command = commands.add_parser(
        "from-commit",
        parents=[shared],
        help="write the spec that keeps a bug fix guarded, from the commit that made it",
        description=(
            "Undo each code hunk of a commit that fixes a bug, one at a time, run the tests the "
            "commit adds or changes, and put the code back.  Prints a spec for the hunks a test "
            "noticed, for you to review; nothing is applied."
        ),
    )
    from_commit_command.add_argument("commit", metavar="SHA", help="the commit that fixes the bug")
    from_commit_command.add_argument(
        "--cmd",
        metavar="CMD",
        help="the command that starts the test runner; the commit's tests are added to it "
        "(default: pytest, go test, cargo test, dart test, flutter test, npx jest, "
        "npx vitest run or node --test, from the test files)",
    )
    from_commit_command.add_argument(
        "--out",
        type=pathlib.Path,
        metavar="FILE",
        help="write the spec to FILE, a new .txt or .json file, instead of printing it",
    )
    from_commit_command.set_defaults(handler=_from_commit)

    suggest_command = commands.add_parser(
        "suggest",
        parents=[shared],
        help="break the lines you changed, one small edit at a time, and list what no test notices",
        description=(
            "Break the lines of code a change wrote, one small edit at a time, run your tests "
            "against each, and put the code back.  Lists every edit no test noticed, for you to "
            "judge.  Without a SHA or --since, the change is what you have not committed yet."
        ),
    )
    suggest_command.add_argument(
        "commit",
        nargs="?",
        metavar="SHA",
        help="a commit: the lines it changed, or a merge brought in, where they are now",
    )
    suggest_command.add_argument(
        "--since",
        metavar="REV",
        help="everything changed since your branch left REV, such as main, committed or not",
    )
    suggest_command.add_argument(
        "--cmd",
        required=True,
        metavar="CMD",
        help="the command that runs your tests, as you would type it here",
    )
    suggest_command.add_argument(
        "--limit",
        type=int,
        default=suggest.LIMIT,
        metavar="N",
        help="try at most N edits, the most telling first (default: %(default)s)",
    )
    suggest_command.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="TEXT",
        help="try only the edits whose name contains TEXT, such as a file "
        "(may be given more than once)",
    )
    suggest_command.add_argument(
        "--out",
        type=pathlib.Path,
        metavar="FILE",
        help="write the edits a test caught as a spec to FILE, a new .txt or .json file",
    )
    suggest_command.set_defaults(handler=_suggest)

    restore_command = commands.add_parser(
        "restore",
        help="put back the files a run that was killed left changed",
        description=(
            "Find the copies of originals that a killed run left in the temp folder, and put "
            "each file back byte for byte.  A file that has changed since the run wrote it is "
            "refused, not overwritten."
        ),
    )
    restore_command.set_defaults(handler=_restore)

    convert_command = commands.add_parser(
        "convert",
        parents=[shared],
        help="print a spec in the other format, JSON or plain text",
        description=(
            "Print a .json spec in plain text, or a .txt spec in JSON.  The spec it reads stays "
            "as it is, and what it prints is read back first, to be the same spec."
        ),
    )
    convert_command.add_argument(
        "spec", type=pathlib.Path, metavar="SPEC", help="the spec to convert, .json or .txt"
    )
    convert_command.add_argument(
        "--out",
        type=pathlib.Path,
        metavar="FILE",
        help="write it to FILE, a new file, instead of printing it",
    )
    convert_command.set_defaults(handler=_convert)
    return parser


def _run(args: argparse.Namespace) -> int:
    specs = _load(args)
    if args.only:
        specs = [
            dataclasses.replace(one, mutations=chosen)
            for one in specs
            if (chosen := tuple(m for m in one.mutations if any(t in m.name for t in args.only)))
        ]
        if not specs:
            wanted = " or ".join(f'"{text}"' for text in args.only)
            raise UsageError(f"no mutation's name contains {wanted}")
    if args.low_priority:
        process.lower_priority()
    _tell_of_copies_left()

    paint = colour.for_stream(sys.stdout)
    several = len(specs) > 1
    results: list[tuple[Spec, list[run.Verdict]]] = []
    with process.interrupted_by_sigterm():
        for one in specs:
            indent = ""
            if several:
                print(("\n" if results else "") + _shown(one.path), flush=True)
                indent = "  "
            verdicts = run.run_spec(
                one,
                baseline=not args.no_baseline,
                report=lambda line, indent=indent: print(indent + paint.line(line), flush=True),
            )
            results.append((one, verdicts))

    print()
    if several:
        width = max(len(_shown(one.path)) for one, _ in results)
        for one, verdicts in results:
            shown = paint.count(_caught(verdicts), _all_caught(verdicts))
            print(f"{_shown(one.path).ljust(width)}  {shown}")
            for verdict in verdicts:
                if verdict.kind != run.CAUGHT:
                    print(f"    {paint.line(str(verdict))}")
        print()
    every = [verdict for _, verdicts in results for verdict in verdicts]
    print(paint.count(_caught(every), _all_caught(every)))
    _append_step_summary(results)
    return 0 if _all_caught(every) else 1


def _summary_cell(text: str) -> str:
    # Character references make punctuation literal, not Markdown or HTML syntax.
    # Keep each value on one line, without terminal control characters.
    return "".join(
        f"&#{ord(char)};" if char in string.punctuation else char if char.isprintable() else " "
        for char in text
    )


def _run_summary(results: list[tuple[Spec, list[run.Verdict]]]) -> str:
    """The plain Markdown for an Actions step summary, without running mutations."""
    rows = []
    for one, verdicts in results:
        for verdict in verdicts:
            if verdict.kind != run.CAUGHT:
                fields = (_shown(one.path), verdict.name, verdict.kind, verdict.detail)
                rows.append("| " + " | ".join(_summary_cell(field) for field in fields) + " |")
    lines = []
    if rows:
        lines.extend(["| Spec | Mutation | Verdict | Reason |", "| --- | --- | --- | --- |"])
        lines.extend(rows)
        lines.append("")
    lines.append(_caught([verdict for _, verdicts in results for verdict in verdicts]))
    return "\n\n" + "\n".join(lines) + "\n"


def _append_step_summary(results: list[tuple[Spec, list[run.Verdict]]]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with pathlib.Path(path).open("a", encoding="utf-8", newline="\n") as summary:
            summary.write(_run_summary(results))
    except OSError as error:
        # The summary is additional reporting, not the test verdict.
        _error(f"cannot write GitHub step summary: {error.strerror or type(error).__name__}")


def _tell_of_copies_left() -> None:
    """Say when a killed run may have left a file broken.

    Its clean run would then fail, or its old text be gone, with no word of
    why.  The run still goes ahead: the copies may belong to another project,
    and putting them back is for you to choose.
    """
    left = restore.waiting()
    if left == 1:
        _error(
            f"a run that was stopped left 1 copy of an original in {restore.folder()}; "
            "seeitfail restore puts its file back"
        )
    elif left:
        _error(
            f"a run that was stopped left {left} copies of originals in {restore.folder()}; "
            "seeitfail restore puts their files back"
        )


def _check(args: argparse.Namespace) -> int:
    specs = _load(args)
    paint = colour.for_stream(sys.stdout)
    several = len(specs) > 1
    total = stale = offered = 0
    fixed: list[str] = []
    for one in specs:
        # Once per spec: finding the path to show costs two lookups on disk.
        prefix = f"{_shown(one.path)}: " if several else ""
        offers: dict[int, rewrite.Texts] = {}
        for index, mutation in enumerate(one.mutations):
            total += 1
            label = prefix + mutation.name
            problems = check.problems(mutation, one.root)
            if problems:
                stale += 1
                print(paint.line(f"STALE {label}: {'; '.join(problems)}"))
                found = check.reanchored(mutation, one.root)
                if isinstance(found, reanchor.Offer):
                    offered += 1
                    offers[index] = (found.old, found.new)
                    _show_offer(found)
                elif found:
                    print(f"  nothing offered: {found}")
            elif args.verbose:
                print(f"ok {label}")
        if args.fix and offers:
            base = args.root.resolve() if args.root else None
            rewrite.write(one.path, offers, base)
            again = spec.load(one.path, base)
            for index in offers:
                mutation = again.mutations[index]
                problems = check.problems(mutation, again.root)
                if problems:
                    print(
                        paint.line(
                            f"STALE {prefix}{mutation.name}, as fixed: {'; '.join(problems)}"
                        )
                    )
                else:
                    fixed.append(
                        f"seeitfail run {_shown(one.path)} --only {_quoted(mutation.name)}"
                    )
    if stale or args.verbose:
        print()
    if fixed:
        print(
            f"Fixed {_count(len(fixed), 'mutation')} in the specs; unproved until "
            f"{'it runs' if len(fixed) == 1 else 'they run'}:"
        )
        for command in fixed:
            print(f"  {command}")
        print()
    elif offered:
        print(
            f"{_count(offered, 'mutation')} offered; check --fix writes "
            f"{'it' if offered == 1 else 'them'} into the specs\n"
        )
    up_to_date = total - stale + len(fixed)
    print(
        paint.count(f"{up_to_date} of {_count(total, 'mutation')} up to date", up_to_date == total)
    )
    return 0 if up_to_date == total else 1


def _show_offer(found: reanchor.Offer) -> None:
    print(
        f"  it moved to line {found.line} ({round(found.alike * 100)}% alike); "
        "this mutation would fit it, unproved until it runs:"
    )
    _show_texts(found.old, found.new)


def _show_texts(old: str, new: str) -> None:
    for label, text in (("old", old), ("new", new)):
        for number, line in enumerate(text.split("\n")):
            print(f"    {label if number == 0 else '   '} | {line}".rstrip())


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _list(args: argparse.Namespace) -> int:
    specs = _load(args)
    for one in specs:
        if len(specs) > 1:
            print(_shown(one.path))
        for mutation in one.mutations:
            suffix = f" [os: {', '.join(mutation.os)}]" if mutation.os else ""
            print(("  " if len(specs) > 1 else "") + mutation.name + suffix)
    return 0


def _find(args: argparse.Namespace) -> int:
    if (args.file is None) == (args.runs is None):
        raise UsageError("give a FILE, or --runs TEST_FILE, but not both")
    if args.runs is not None and args.lines:
        raise UsageError("--lines goes with a FILE, not with --runs")
    specs = _load(args)
    if args.runs is not None:
        found = find.running(specs, args.runs)
        for item in found:
            print(f"{_shown(item.spec)} | {item.name}")
        verb = "runs" if len(found) == 1 else "run"
        print(f"{_count(len(found), 'mutation')} {verb} {_shown(args.runs)}")
        return 0
    found = find.anchored_in(specs, args.file, _lines(args.lines) if args.lines else None)
    for item in found:
        where = f"line {item.line}" if item.line is not None else "no longer applies"
        print(f"{_shown(item.spec)} | {where} | {item.name}")
    print(f"{_count(len(found), 'mutation')} anchored in {_shown(args.file)}")
    return 1 if any(item.line is None for item in found) else 0


def _from_commit(args: argparse.Namespace) -> int:
    root = args.root.resolve() if args.root else spec.project_root(pathlib.Path.cwd())
    _new_file(args.out)
    prefix = _command(args.cmd) if args.cmd is not None else None

    def say(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    with process.interrupted_by_sigterm():
        result = from_commit.build(root, args.commit, prefix=prefix, report=say)
    for line in result.skipped:
        say(f"left alone {line}")
    written = result.mutations
    if written and args.out is None:
        _print_spec(trial.render(result.about, written))
    where = ""
    if written and args.out is not None:
        where = f", in {_shown(_write_spec(args.out, result.about, written))}"
    total = len(result.outcomes)
    say(
        f"{len(written)} of {_count(total, 'code hunk')} guarded{where}"
        + ("; review the spec before you keep it" if written else "")
    )
    return 0 if written and len(written) == total else 1


def _print_spec(text: str) -> None:
    # Sent to a file, it has to be the spec that --out would write; Windows would otherwise
    # write it in the console's characters, with CRLF.
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdout.write(text)


def _new_file(out: pathlib.Path | None) -> None:
    # A spec that was reviewed and kept must not be replaced by one nobody has read.
    if out is not None and out.exists():
        raise UsageError(f"{out} already exists; give --out a new file")


def _command(text: str) -> list[str]:
    try:
        words = spec.split_command(text)
    except ValueError:
        raise UsageError("--cmd has a quote that is never closed") from None
    if not words:
        raise UsageError("--cmd is empty")
    if re.match(r"\w+=", words[0]) or not _SHELL.isdisjoint(words):
        raise UsageError(
            "--cmd runs one program, without a shell: put a command line with &&, a pipe or a "
            "variable in a script, or, where sh is on PATH, in quotes after sh -c"
        )
    return words


def _write_spec(out: pathlib.Path, about: str, mutations: Sequence[Mutation]) -> pathlib.Path:
    """Write [mutations] to [out], or beside it as .json when text cannot hold them: where to.

    The runs behind them are done by now, so nothing here may lose them.
    """
    as_json = out.suffix.lower() == ".json"
    text = trial.render(about, mutations, as_json=as_json)
    if trial.needs_json(text) and not as_json:
        beside, number = out.with_suffix(".json"), 2
        while beside.exists():
            beside, number = out.with_name(f"{out.stem}-{number}.json"), number + 1
        out = beside
    # The first spec of a project makes its folder.
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    return out


def _suggest(args: argparse.Namespace) -> int:
    root = args.root.resolve() if args.root else spec.project_root(pathlib.Path.cwd())
    if args.commit is not None and args.since is not None:
        raise UsageError("give a SHA, or --since REV, but not both")
    if args.limit < 1:
        raise UsageError(f"--limit {args.limit}: at least one edit has to be tried")
    _new_file(args.out)
    cmd = tuple(_command(args.cmd))
    # The command runs where you typed it, as it would without seeitfail.
    here = pathlib.Path.cwd().resolve()
    cwd = here.relative_to(root).as_posix() if here.is_relative_to(root) and here != root else ""
    shown = f"`{args.cmd.strip()}`"  # with its quotes, as you typed it
    progress = colour.for_stream(sys.stderr)

    def say(line: str) -> None:
        print(progress.line(line), file=sys.stderr, flush=True)

    plan = suggest.plan(root, args.commit, args.since)
    for line in plan.skipped:
        say(f"left alone {line}")
    if not plan.edits:
        say(f"nothing to try in {plan.change}: no edit fits a line of code it wrote")
        return 0
    names = args.only or [""]
    edits = [edit for edit in plan.edits if any(text in edit.mutation.name for text in names)]
    if not edits:
        wanted = " or ".join(f'"{text}"' for text in args.only)
        raise UsageError(f"no edit's name contains {wanted}")
    _tell_of_copies_left()

    found: list[suggest.Tried] = []
    with process.interrupted_by_sigterm():
        say(f"{shown} runs once on the untouched code first")
        clean = process.run(cmd, root / cwd)
        if clean.code != 0:
            raise ChangeError(
                f"{shown} fails on the untouched code, so its failures would say nothing "
                f"about an edit: {runners.why(cmd, clean)}"
            )
        most = min(len(edits), args.limit)
        # A clean run may have found everything built already.
        roughly = "at least" if runners.builds(cmd) else "about"
        say(
            f"{shown} passes on the untouched code, in {_time(clean.seconds)}; "
            f"{_count(most, 'edit')} to try, a run each: "
            f"{roughly} {_time(most * clean.seconds)}"
        )
        try:
            for tried in suggest.search(
                root, edits, cmd, cwd, limit=args.limit, clean_seconds=clean.seconds
            ):
                found.append(tried)
                say(str(tried))
        finally:
            _show_missed(found)  # also when you stop it: each was found
        unrestored = _unrestored(cmd, root / cwd, shown)
    paint = colour.for_stream(sys.stdout)
    kinds = collections.Counter(tried.kind for tried in found)
    good = bool(kinds[run.CAUGHT]) and not kinds[run.MISSED] and not unrestored
    line = f"{kinds[run.CAUGHT]} of {_count(len(found), 'edit')} caught, {kinds[run.MISSED]} missed"
    if kinds[run.SKIP]:
        line += f", {kinds[run.SKIP]} proved nothing"
    print(paint.count(line, good))
    covered, left = suggest.untried(edits, found)
    if covered:
        what = "it changes" if covered == 1 else "they change"
        print(f"{_count(covered, 'more edit')} not tried: a missed one covers what {what}")
    if left:
        print(f"{_count(left, 'more edit')} not tried: --limit {len(edits)} takes them all")
    if unrestored:
        print(paint.line(unrestored))
    if args.out is not None:
        _keep(args.out, plan.change, found)
    return 0 if good else 1


def _show_missed(found: list[suggest.Tried]) -> None:
    """The edits no test noticed, by file and line, with what each says about the tests."""
    paint = colour.for_stream(sys.stdout)
    edits = [tried.edit for tried in found if tried.kind == run.MISSED]
    print(flush=True)
    for edit in sorted(edits, key=lambda edit: (edit.mutation.file, edit.line)):
        print(paint.line(f"MISSED {edit.mutation.file}, line {edit.line}: {edit.means}"))
        _show_texts(edit.old, edit.new)
        print(flush=True)


def _unrestored(cmd: tuple[str, ...], cwd: pathlib.Path, shown: str) -> str:
    """Run [cmd] on the restored code when it may still hold a broken build: what to say if so."""
    if not runners.restore_run_needed(cmd):
        return ""
    again = process.run(cmd, cwd)
    if again.code == 0:
        return ""
    said = f"fails on the restored code: {runners.why(cmd, again)}"
    return str(run.Verdict(run.UNRESTORED, shown, said))


def _keep(out: pathlib.Path, change: str, found: list[suggest.Tried]) -> None:
    """Write the caught edits in [found] to [out] as a spec; the missed ones are for you."""
    kept = [tried.kept for tried in found if tried.kept]
    if not kept:
        print(f"nothing written to {_shown(out)}: no edit was caught by a test with a name")
        return
    about = f"Found by seeitfail suggest in {change}: a test caught each of these."
    out = _write_spec(out, about, kept)
    print(
        f"{_count(len(kept), 'caught edit')} written to {_shown(out)}; "
        "review the spec before you keep it"
    )


def _time(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} s"
    if seconds < 100:
        return f"{seconds:.0f} s"
    if seconds < 6000:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def _convert(args: argparse.Namespace) -> int:
    _new_file(args.out)
    suffix, content = convert.convert_spec(
        args.spec, root=args.root.resolve() if args.root else None
    )
    if args.out is not None and args.out.suffix.lower() != suffix:
        raise UsageError(f"{args.spec} converts to a {suffix} file, so --out cannot be {args.out}")
    if args.out is None:
        _print_spec(content)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(content, encoding="utf-8", newline="\n")
        print(
            f"{_shown(args.out)} written; {_shown(args.spec)} is as it was: "
            "keep only one of the two"
        )
    left = convert.comments(args.spec) if suffix == ".json" else 0
    if left:
        _error(f"JSON has no comments: {_count(left, 'comment line')} left out")
    return 0


def _restore(args: argparse.Namespace) -> int:
    results = restore.restore_all()
    if not results:
        print(f"nothing to restore: no run left a copy in {restore.folder()}")
        return 0
    for result in results:
        print(result)
    counted = [result for result in results if result.kind != restore.IN_USE]
    back = sum(result.kind in (restore.RESTORED, restore.ALREADY_BACK) for result in counted)
    print()
    if not counted:
        print("nothing to put back: every copy belongs to a run that is still going")
        return 0
    print(f"{back} of {_count(len(counted), 'file')} put back")
    return 0 if back == len(counted) else 1


def _load(args: argparse.Namespace) -> list[Spec]:
    root = args.root.resolve() if args.root else None
    paths = spec.find(args.specs, root or spec.project_root(pathlib.Path.cwd()))
    return [spec.load(path, root) for path in paths]


def _lines(text: str) -> tuple[int, int]:
    first, _, last = text.partition("-")
    try:
        span = (int(first), int(last or first))
    except ValueError:
        raise UsageError(f"--lines takes FIRST-LAST, such as 40-80, not {text!r}") from None
    if span[0] > span[1]:
        raise UsageError(f"--lines {text}: the first line comes after the last")
    return span


def _caught(verdicts: list[run.Verdict]) -> str:
    here = [verdict for verdict in verdicts if not verdict.elsewhere]
    counted = [verdict for verdict in here if verdict.kind != run.UNRESTORED]
    caught = sum(verdict.kind == run.CAUGHT for verdict in counted)
    left = len(verdicts) - len(here)
    return f"{caught} of {len(counted)} caught" + (f", {left} for another system" if left else "")


def _all_caught(verdicts: list[run.Verdict]) -> bool:
    return all(verdict.kind == run.CAUGHT or verdict.elsewhere for verdict in verdicts)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _shown(path: pathlib.Path) -> str:
    """[path] relative to the current folder when it is below it, for output."""
    try:
        return path.resolve().relative_to(pathlib.Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _error(message: str) -> None:
    print(f"seeitfail: {message}", file=sys.stderr)
