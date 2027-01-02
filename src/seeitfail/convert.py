"""Convert a spec file between JSON (.json) and plain text (.txt)."""

from __future__ import annotations

import json
import pathlib
import re
import tempfile

from seeitfail import spec
from seeitfail.spec import SpecError

_MARKERS = frozenset({"--- old", "--- new", "--- end"})
_SINGLE_LINE_FIELDS = ("name", "file", "cwd", "junit", "note")


def convert_spec(
    path: pathlib.Path, *, root: pathlib.Path | None = None
) -> tuple[str, str]:
    """Return ``(suffix, content)`` with [path] converted to the other spec format.

    Raises ``SpecError`` if [path] is not a valid ``.txt`` or ``.json`` spec, or
    if the text format cannot faithfully represent a field from a JSON spec.
    """
    suffix = path.suffix.lower()
    if suffix not in spec.SPEC_SUFFIXES:
        raise SpecError(f"{path}: expected a .json or .txt spec file")

    original = spec.load(path, root)
    raw_text = path.read_text(encoding="utf-8-sig")
    if suffix == ".json":
        raw = json.loads(raw_text)
        target_suffix = ".txt"
        content = _to_text(path, raw, original)
    else:
        raw = spec._parse_text(path, raw_text)
        target_suffix = ".json"
        content = _to_json(raw)

    _verify_round_trip(path, target_suffix, content, original, root)
    return target_suffix, content


def _to_json(raw: dict) -> str:
    data: dict = {}
    for key in ("format", "about", "root", "junit"):
        if key in raw:
            data[key] = raw[key]
    data["mutations"] = [_json_mutation(m) for m in raw["mutations"]]
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _json_mutation(raw: dict) -> dict:
    order = ("name", "file", "old", "new", "cmd", "expect", "cwd", "timeout", "junit", "note")
    return {key: raw[key] for key in order if key in raw}


def _to_text(path: pathlib.Path, raw: dict, original: spec.Spec) -> str:
    for key in ("about", "root", "junit"):
        if key in raw and _has_newline(raw[key]):
            raise SpecError(
                f'{path}: the spec field "{key}" contains a line break, '
                "which the text format cannot represent"
            )

    lines: list[str] = []
    for key in ("format", "about", "root", "junit"):
        if key in raw:
            lines.append(f"{key}: {raw[key]}")
    if lines:
        lines.append("")

    for raw_m, mutation in zip(raw["mutations"], original.mutations, strict=True):
        owner = f'mutation "{mutation.name}"'
        for field in _SINGLE_LINE_FIELDS:
            if field in raw_m and _has_newline(raw_m[field]):
                raise SpecError(
                    f'{path}: {owner}, field "{field}" contains a line break, '
                    "which the text format cannot represent"
                )
        for text in mutation.expect:
            if _has_newline(text):
                raise SpecError(
                    f'{path}: {owner}, field "expect" contains a line break, '
                    "which the text format cannot represent"
                )
        for block_field in ("old", "new"):
            value = getattr(mutation, block_field)
            if "\r" in value:
                raise SpecError(
                    f'{path}: {owner}, field "{block_field}" contains a carriage return, '
                    "which the text format cannot represent"
                )
            for line in value.splitlines():
                if line.rstrip() in _MARKERS:
                    raise SpecError(
                        f'{path}: {owner}, field "{block_field}" contains a line reading '
                        f'"{line.rstrip()}", which the text format cannot represent'
                    )

        lines.append(f"=== {mutation.name}")
        lines.append(f"file: {mutation.file}")
        if isinstance(mutation.cmd, str):
            if _has_newline(mutation.cmd):
                raise SpecError(
                    f'{path}: {owner}, field "cmd" contains a line break, '
                    "which the text format cannot represent"
                )
            lines.append(f"shell: {mutation.cmd}")
        else:
            for word in mutation.cmd:
                if _has_newline(word):
                    raise SpecError(
                        f'{path}: {owner}, field "cmd" contains a line break, '
                        "which the text format cannot represent"
                    )
            quoted = " ".join(_quote_word(word) for word in mutation.cmd)
            try:
                reparsed = spec.split_command(quoted)
            except ValueError as exc:
                raise SpecError(
                    f'{path}: {owner}, field "cmd" cannot be represented in text format: {exc}'
                ) from exc
            if tuple(reparsed) != mutation.cmd:
                raise SpecError(
                    f'{path}: {owner}, field "cmd" cannot be represented accurately in text format'
                )
            lines.append(f"cmd: {quoted}")
        for text in mutation.expect:
            lines.append(f"expect: {text}")
        if "cwd" in raw_m:
            lines.append(f"cwd: {raw_m['cwd']}")
        if "timeout" in raw_m and raw_m["timeout"] is not None:
            lines.append(f"timeout: {raw_m['timeout']}")
        if "junit" in raw_m:
            lines.append(f"junit: {raw_m['junit']}")
        if "note" in raw_m:
            lines.append(f"note: {raw_m['note']}")
        lines += ["--- old", mutation.old, "--- new", mutation.new, "--- end", ""]
    return "\n".join(lines)


def _quote_word(word: str) -> str:
    if word and not re.search(r"""[\s'"]""", word):
        return word
    return "'" + word.replace("'", "'\"'\"'") + "'"


def _has_newline(value: object) -> bool:
    return isinstance(value, str) and ("\n" in value or "\r" in value)


def _verify_round_trip(
    source_path: pathlib.Path,
    target_suffix: str,
    content: str,
    original: spec.Spec,
    root: pathlib.Path | None,
) -> None:
    with tempfile.TemporaryDirectory(prefix="seeitfail-convert-") as folder:
        candidate = pathlib.Path(folder) / f"spec{target_suffix}"
        candidate.write_text(content, encoding="utf-8", newline="")
        try:
            loaded = spec.load(candidate, root if root is not None else original.root)
        except SpecError as exc:
            raise SpecError(
                f"{source_path}: converted spec could not be read back: {exc}"
            ) from exc

    if loaded.about != original.about:
        raise SpecError(
            f'{source_path}: field "about" did not round-trip in {target_suffix} format'
        )
    if len(loaded.mutations) != len(original.mutations):
        raise SpecError(f"{source_path}: mutation count changed during conversion")
    for before, after in zip(original.mutations, loaded.mutations, strict=True):
        if before == after:
            continue
        for field in ("file", "old", "new", "cmd", "expect", "cwd", "timeout", "junit", "note"):
            if getattr(before, field) != getattr(after, field):
                raise SpecError(
                    f'{source_path}: mutation "{before.name}", field "{field}" '
                    f"did not round-trip in {target_suffix} format"
                )
        raise SpecError(
            f'{source_path}: mutation "{before.name}", field "name" '
            f"did not round-trip in {target_suffix} format"
        )
