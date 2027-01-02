"""Writing a spec in the other format: JSON as plain text, and plain text as JSON.

Both formats are read into the same ``Spec``, and that is the proof: what is
written is read back, and has to say exactly what the first spec does.
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import re
import tempfile

from seeitfail import spec
from seeitfail.spec import Spec, SpecError

_MARKERS = frozenset({"--- old", "--- new", "--- end"})


def convert_spec(path: pathlib.Path, *, root: pathlib.Path | None = None) -> tuple[str, str]:
    """Return ``(suffix, content)`` with the spec at [path] in the other format.

    [root] is what the spec is loaded with.  Raises SpecError when [path] is
    not a valid spec, or when plain text cannot hold what a JSON one says.
    """
    suffix = path.suffix.lower()
    if suffix not in spec.SPEC_SUFFIXES:
        raise SpecError(f"{path}: expected a .json or .txt spec file")
    base = root if root is not None else spec.project_root(path)
    original = spec.load(path, base)
    data = spec.read(path)
    if suffix == ".json":
        _refuse_what_text_cannot_hold(path, data)
        suffix, content = ".txt", text(data)
    else:
        # In the order the guide shows them, with the code beside its file.
        first = ("name", "file", "old", "new")
        mutations = [{**{key: one[key] for key in first}, **one} for one in data["mutations"]]
        content = json.dumps({**data, "mutations": mutations}, indent=2, ensure_ascii=False) + "\n"
        suffix = ".json"
    _read_back(original, suffix, content, base)
    return suffix, content


def text(data: dict) -> str:
    """[data], in the shape of a JSON spec, in the plain-text format.

    Some of what JSON can say, plain text cannot, and comes out as something
    else, so whoever asks for it reads it back.
    """
    lines = [f"{key}: {value}" for key, value in data.items() if key != "mutations"]
    if lines:
        lines.append("")
    for mutation in data["mutations"]:
        cmd = mutation["cmd"]
        lines += [f"=== {mutation['name']}", f"file: {mutation['file']}"]
        lines.append(f"shell: {cmd}" if isinstance(cmd, str) else f"cmd: {spec.join_command(cmd)}")
        for key, value in mutation.items():
            if key == "expect":
                lines += [
                    f"expect: {one}" for one in ([value] if isinstance(value, str) else value)
                ]
            elif key == "os":
                lines.append(f"os: {value if isinstance(value, str) else ', '.join(value)}")
            elif key not in ("name", "file", "old", "new", "cmd") and value is not None:
                lines.append(f"{key}: {value}")
        lines += ["--- old", mutation["old"], "--- new", mutation["new"], "--- end", ""]
    return "\n".join(lines)


def comments(path: pathlib.Path) -> int:
    """How many comment lines the text spec at [path] has; JSON has no place for them."""
    source = path.read_text(encoding="utf-8-sig")
    outside = re.sub(r"^\s*--- old\s*$.*?^--- end\s*$", "", source, flags=re.M | re.S)
    return len(re.findall(r"^\s*#", outside, re.M))


def _refuse_what_text_cannot_hold(path: pathlib.Path, data: dict) -> None:
    """Raise SpecError for a line break or a marker in the wrong place, and say where it is."""
    fields = {key: value for key, value in data.items() if key != "mutations"}
    owners = [("the spec", fields)]
    owners += [(f'mutation "{mutation["name"]}"', mutation) for mutation in data["mutations"]]
    for owner, fields in owners:
        for key, value in fields.items():
            for one in value if isinstance(value, list) else [value]:
                wrong = _unwritable(one, code=key in ("old", "new")) if isinstance(one, str) else ""
                if wrong:
                    raise SpecError(
                        f'{path}: {owner}, field "{key}" contains {wrong}, '
                        "which the text format cannot represent"
                    )


def _unwritable(value: str, *, code: bool) -> str:
    """What in [value] a text spec has no way to write, or an empty string."""
    if not code:
        return "a line break" if "\n" in value or "\r" in value else ""
    if "\r" in value:
        return "a carriage return"
    marker = next((line.rstrip() for line in value.split("\n") if line.rstrip() in _MARKERS), "")
    return f'a line reading "{marker}"' if marker else ""


def _read_back(original: Spec, suffix: str, content: str, base: pathlib.Path) -> None:
    """Raise SpecError, and say where, unless [content] reads as the very spec [original] is."""
    with tempfile.TemporaryDirectory(prefix="seeitfail-") as folder:
        path = pathlib.Path(folder) / f"spec{suffix}"
        path.write_text(content, encoding="utf-8", newline="")
        try:
            again = spec.load(path, base)
        except SpecError as exc:
            said = str(exc).replace(str(path), "the new spec")
            raise SpecError(f"{original.path} cannot be converted: {said}") from exc
    pairs = [
        (f'mutation "{before.name}"', before, after)
        for before, after in zip(original.mutations, again.mutations, strict=False)
    ]
    pairs.append(("the spec", original, dataclasses.replace(again, path=original.path)))
    for owner, before, after in pairs:
        for field in dataclasses.fields(before):
            if getattr(before, field.name) != getattr(after, field.name):
                raise SpecError(
                    f'{original.path}: {owner}, field "{field.name}" would read back '
                    f"as something else from a {suffix} file"
                )
