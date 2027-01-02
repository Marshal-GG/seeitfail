"""Spec files: which text to break, in which file, and which test must notice.

A spec is written in plain text (a .txt file) or in JSON (a .json file); both
formats are described in docs/01_guide/01_writing_specs.md.  A text spec is
read into the same shape as a JSON one, and then both are checked alike.
Everything a spec gets wrong is reported before anything runs, because a
mistake in a spec does not fail loudly on its own: a misspelt field is simply
never read, and the check it was meant to make never happens.
"""

from __future__ import annotations

import glob
import json
import os
import pathlib
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NoReturn

FORMAT = 1
DEFAULT_FOLDER = "seeitfail"
SPEC_SUFFIXES = (".txt", ".json")

_SPEC_FIELDS = ("format", "about", "root", "junit", "mutations")
_REQUIRED = ("name", "file", "old", "new", "cmd")
_OPTIONAL = ("expect", "cwd", "timeout", "junit", "note", "os")
_TEXT_FIELDS = ("name", "file", "old", "new", "cwd", "junit", "note")

# The fields of a text spec: its own, before the first mutation, and a
# mutation's.  "cmd" gives a command's words, run directly, and "shell" a
# line for the system shell; both become a JSON spec's "cmd".
_TEXT_SPEC_FIELDS = ("format", "about", "root", "junit")
_TEXT_MUTATION_FIELDS = ("file", "cmd", "shell", "expect", "cwd", "timeout", "junit", "note", "os")
_TEXT_FIELD = re.compile(r"([a-z]+):(.*)")

# The systems a mutation can be for, as a spec writes them, and as a person does.
SYSTEMS = {"windows": "Windows", "linux": "Linux", "macos": "macOS"}


class SpecError(ValueError):
    """A spec that cannot be used at all, as opposed to a mutation that is not caught."""


@dataclass(frozen=True)
class Mutation:
    """One deliberate break: replace ``old`` with ``new`` in ``file``, then run ``cmd``.

    ``file`` and ``cwd`` are relative to the spec's root.  A string ``cmd``
    runs in the system shell; a tuple runs directly.  ``os`` names the
    systems it is for, of ``SYSTEMS``; when empty, it is for all of them.
    """

    name: str
    file: str
    old: str
    new: str
    cmd: str | tuple[str, ...]
    expect: tuple[str, ...] = ()
    cwd: str = ""
    timeout: float | None = None
    junit: str | None = None
    note: str = ""
    os: tuple[str, ...] = ()

    @property
    def command_text(self) -> str:
        """The command as one line of text, for messages."""
        return self.cmd if isinstance(self.cmd, str) else " ".join(self.cmd)


@dataclass(frozen=True)
class Spec:
    """A spec file, read and checked.  ``root`` is an absolute path."""

    path: pathlib.Path
    root: pathlib.Path
    mutations: tuple[Mutation, ...]
    about: str = ""


def project_root(start: pathlib.Path) -> pathlib.Path:
    """The top of the git repository that holds [start].

    Outside any git repository, the current directory.
    """
    folder = start.resolve()
    if not folder.is_dir():
        folder = folder.parent
    for candidate in (folder, *folder.parents):
        if (candidate / ".git").exists():
            return candidate
    return pathlib.Path.cwd()


def find(patterns: list[str], root: pathlib.Path) -> list[pathlib.Path]:
    """The spec files that [patterns] name, each once, in name order.

    A pattern may be a file, a folder (every .txt and .json file in it), or a
    glob.  Globs are expanded here as well as by the shell, because cmd.exe
    and PowerShell pass them on unexpanded.  With no patterns, every spec in
    the ``seeitfail`` folder at [root].
    """
    if not patterns:
        patterns = [str(root / DEFAULT_FOLDER)]
        if not (root / DEFAULT_FOLDER).is_dir():
            raise SpecError(
                f"no spec files were given, and there is no {DEFAULT_FOLDER} folder in {root}"
            )
    chosen: dict[str, pathlib.Path] = {}
    for pattern in patterns:
        if any(char in pattern for char in "*?["):
            hits = [pathlib.Path(hit) for hit in glob.glob(pattern, recursive=True)]
        elif os.path.isdir(pattern):
            hits = [
                path
                for path in pathlib.Path(pattern).rglob("*")
                if path.suffix.lower() in SPEC_SUFFIXES and path.is_file()
            ]
        else:
            hits = [pathlib.Path(pattern)]
        if not hits:
            raise SpecError(f"no spec file matches {pattern}")
        for hit in hits:
            chosen.setdefault(os.path.normcase(str(hit.resolve())), hit)
    return [chosen[key] for key in sorted(chosen)]


def read(path: pathlib.Path) -> dict:
    """What the spec at [path] says, in the shape of a JSON spec; ``load`` checks it."""
    try:
        # utf-8-sig, because some Windows editors start a file with a byte
        # order mark.
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise SpecError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise SpecError(f"{path} is not UTF-8 text") from exc
    if path.suffix.lower() == ".txt":
        return _parse_text(path, text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecError(
            f"{path}: not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc


def load(path: pathlib.Path, root: pathlib.Path | None = None) -> Spec:
    """Read and check the spec at [path].

    The spec's own ``root`` is relative to [root]; without one, to the top
    of the git repository the spec is in.
    """
    data = read(path)
    if not isinstance(data, dict):
        raise SpecError(f'{path}: expected a JSON object with a "mutations" list')
    _no_unknown_fields(path, data, _SPEC_FIELDS, "the spec")

    version = data.get("format", FORMAT)
    if isinstance(version, bool) or version != FORMAT:
        raise SpecError(
            f'{path}: "format" is {version!r}, and this version of seeitfail reads format {FORMAT}'
        )
    for key in ("about", "root", "junit"):
        if key in data and not isinstance(data[key], str):
            raise SpecError(f'{path}: "{key}" must be a string')
    raw_mutations = data.get("mutations")
    if not isinstance(raw_mutations, list) or not raw_mutations:
        raise SpecError(f'{path}: "mutations" must be a list with at least one mutation')

    mutations = tuple(
        _mutation(path, index, raw, data.get("junit")) for index, raw in enumerate(raw_mutations, 1)
    )
    seen: set[str] = set()
    for mutation in mutations:
        if mutation.name in seen:
            raise SpecError(
                f'{path}: two mutations are named "{mutation.name}"; names must be unique'
            )
        seen.add(mutation.name)

    base = root if root is not None else project_root(path)
    return Spec(
        path=path,
        root=(base / data.get("root", "")).resolve(),
        mutations=mutations,
        about=data.get("about", ""),
    )


def split_command(text: str) -> list[str]:
    """[text] split into words the way a POSIX shell splits them, keeping backslashes.

    Quotes group words, but a backslash is kept as it is, so that a Windows
    path such as ``.\\gradlew.bat`` survives.  Raises ValueError for a quote
    that is never closed.
    """
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return list(lexer)


def join_command(words: Sequence[str]) -> str:
    """The one line that ``split_command`` splits into [words]."""
    return " ".join(
        word
        if word and not re.search(r"[\s'\"]", word)
        else "'" + word.replace("'", "'\"'\"'") + "'"
        for word in words
    )


def _parse_text(path: pathlib.Path, text: str) -> dict:
    """The spec in [text], written in the plain-text format, in the shape of a JSON spec.

    The spec's own fields come first, then each mutation::

        about: what the mutations in this file protect

        === the mutation's name
        file: the file to change
        cmd: the command that should notice
        expect: a text its output must show
        --- old
        the exact text to replace
        --- new
        the text to put in its place
        --- end

    Lines between the markers are taken exactly as they are, indentation and
    all; the markers themselves must start at the beginning of a line.
    Elsewhere, blank lines and lines starting with ``#`` are ignored.
    """

    def fail(number: int, message: str) -> NoReturn:
        raise SpecError(f"{path}, line {number}: {message}")

    data: dict = {}
    mutations: list[dict] = []
    current: dict | None = None
    started = 0
    block: list[str] = []
    stage = "fields"  # then "old", "new", and "done" after "--- end"

    for number, line in enumerate(text.splitlines(), 1):
        if current is not None and stage in ("old", "new"):
            marker = line.rstrip()
            closing = "--- new" if stage == "old" else "--- end"
            if marker == closing:
                current[stage] = "\n".join(block)
                block, stage = [], "new" if stage == "old" else "done"
            elif marker in ("--- old", "--- new", "--- end"):
                fail(number, f'"{marker}" inside the {stage} text, which ends at "{closing}"')
            else:
                block.append(line)
            continue

        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("==="):
            if current is not None and stage != "done":
                fail(number, f'the mutation on line {started} has no "--- old" block')
            current = {"name": stripped[3:].strip()}
            mutations.append(current)
            started, stage = number, "fields"
            continue
        if stripped == "--- old":
            if current is None or stage != "fields":
                fail(number, '"--- old" must follow a mutation\'s "=== name" line and its fields')
            stage = "old"
            continue
        if stripped in ("--- new", "--- end"):
            fail(number, f'"{stripped}" with no "--- old" before it')

        field = _TEXT_FIELD.fullmatch(stripped)
        if field is None:
            fail(
                number,
                'expected a field such as "file: path/to/file", "=== name" to start a '
                'mutation, or "--- old"',
            )
        key, value = field[1], field[2].strip()
        if current is None:
            target, allowed = data, _TEXT_SPEC_FIELDS
        elif stage == "fields":
            target, allowed = current, _TEXT_MUTATION_FIELDS
        else:
            fail(number, 'a field after "--- end"; start the next mutation with "=== name"')
        if key not in allowed:
            fail(number, f'"{key}" is not a field here; the fields are: {", ".join(allowed)}')
        if key == "expect":
            target.setdefault("expect", []).append(value)
            continue
        if key == "os":
            target.setdefault("os", []).extend(re.findall(r"[^\s,]+", value))
            continue
        if key in ("cmd", "shell"):
            if "cmd" in target:
                fail(number, 'a mutation has one command: "cmd" or "shell", given once')
            if key == "shell":
                target["cmd"] = value
                continue
            try:
                target["cmd"] = split_command(value)
            except ValueError:
                fail(number, "the command has a quote that is never closed")
            continue
        if key in target:
            fail(number, f'"{key}" is given twice')
        target[key] = _number(value) if key in ("timeout", "format") else value

    if current is not None and stage == "fields":
        fail(started, 'this mutation has no "--- old" block')
    if current is not None and stage in ("old", "new"):
        fail(started, 'this mutation has no "--- end"')
    data["mutations"] = mutations
    return data


def _number(text: str) -> int | float | str:
    """[text] as a number when it is one; otherwise as it is, for the checks to refuse."""
    if re.fullmatch(r"\d+", text):
        return int(text)
    if re.fullmatch(r"\d*\.\d+", text):
        return float(text)
    return text


def _mutation(path: pathlib.Path, index: int, raw: object, junit: str | None) -> Mutation:
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: mutation #{index} is not a JSON object")
    name = raw.get("name")
    owner = f'mutation "{name}"' if isinstance(name, str) and name else f"mutation #{index}"
    _no_unknown_fields(path, raw, _REQUIRED + _OPTIONAL, owner)
    for key in _REQUIRED:
        if key not in raw:
            raise SpecError(f'{path}: {owner} has no "{key}"')
    for key in _TEXT_FIELDS:
        if key in raw and not isinstance(raw[key], str):
            raise SpecError(f'{path}: "{key}" in {owner} must be a string')
    for key in ("name", "file", "old"):
        if not raw[key]:
            raise SpecError(f'{path}: "{key}" in {owner} is empty')
    if raw["old"] == raw["new"]:
        raise SpecError(f'{path}: "old" and "new" in {owner} are the same, so nothing would change')

    return Mutation(
        name=raw["name"],
        file=raw["file"],
        old=raw["old"],
        new=raw["new"],
        cmd=_command(path, owner, raw["cmd"]),
        expect=_expect(path, owner, raw.get("expect", [])),
        cwd=raw.get("cwd", ""),
        timeout=_timeout(path, owner, raw.get("timeout")),
        junit=raw.get("junit", junit),
        note=raw.get("note", ""),
        os=_os(path, owner, raw.get("os")),
    )


def _command(path: pathlib.Path, owner: str, cmd: object) -> str | tuple[str, ...]:
    if isinstance(cmd, str) and cmd.strip():
        return cmd
    if isinstance(cmd, list) and cmd and all(isinstance(word, str) and word for word in cmd):
        return tuple(cmd)
    raise SpecError(f'{path}: "cmd" in {owner} must be a command: a string, or a list of strings')


def _expect(path: pathlib.Path, owner: str, expect: object) -> tuple[str, ...]:
    if isinstance(expect, str):
        expect = [expect]
    if isinstance(expect, list) and all(isinstance(text, str) and text for text in expect):
        return tuple(expect)
    raise SpecError(f'{path}: "expect" in {owner} must be a list of non-empty strings')


def _timeout(path: pathlib.Path, owner: str, timeout: object) -> float | None:
    if timeout is None:
        return None
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise SpecError(f'{path}: "timeout" in {owner} must be a number of seconds above zero')
    return float(timeout)


def _os(path: pathlib.Path, owner: str, value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    names = [value] if isinstance(value, str) else value
    if isinstance(names, list) and names and all(isinstance(name, str) for name in names):
        chosen = tuple(dict.fromkeys(name.strip().lower() for name in names))
        if SYSTEMS.keys() >= set(chosen):
            return chosen
    raise SpecError(f'{path}: "os" in {owner} must be one or more of {", ".join(SYSTEMS)}')


def _no_unknown_fields(
    path: pathlib.Path, data: dict, allowed: tuple[str, ...], owner: str
) -> None:
    for key in data:
        if key not in allowed:
            raise SpecError(
                f'{path}: {owner} has a field "{key}" that seeitfail does not know; '
                f"the fields it reads are: {', '.join(allowed)}"
            )
