"""Checking that a spec still fits the code, without running anything."""

from __future__ import annotations

import pathlib

from seeitfail import edit, reanchor, runners
from seeitfail.spec import Mutation


def problems(mutation: Mutation, root: pathlib.Path) -> list[str]:
    """Why [mutation] no longer fits the code under [root]; an empty list when it does.

    Code moves while specs stay put.  An "old" text that no longer matches is
    a check that has quietly stopped existing, and so is an expected test
    that has since been renamed.
    """
    path = root / mutation.file
    if not path.is_file():
        return [f"file not found: {mutation.file}"]
    if mutation.cwd and not (root / mutation.cwd).is_dir():
        return [f"no folder {mutation.cwd}"]
    _, why = edit.mutated(path.read_bytes(), mutation.old, mutation.new, mutation.file)
    if why:
        return [why]
    return (
        runners.dart_stale_names(mutation, root)
        + runners.weak_expects(mutation)
        + runners.timed_expects(mutation)
        + runners.go_stale_names(mutation, root)
        + runners.rspec_stale_names(mutation, root)
        + runners.cargo_stale_names(mutation, root)
        + runners.junit_stale_names(mutation, root)
        + runners.pytest_stale_names(mutation, root)
        + runners.unittest_stale_names(mutation, root)
        + runners.phpunit_stale_names(mutation, root)
        + runners.dotnet_stale_names(mutation, root)
        + runners.js_stale_names(mutation, root)
        + runners.node_stale_names(mutation, root)
        + runners.swift_stale_names(mutation, root)
    )


def reanchored(mutation: Mutation, root: pathlib.Path) -> reanchor.Offer | str:
    """Where the "old" text of [mutation] went, when it is no longer in its file.

    An offer, or why there is none: an empty string when the old text is
    still there, the file cannot be read, or nothing in it comes close.
    """
    try:
        text = (root / mutation.file).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    if mutation.old.replace("\r\n", "\n") in text.replace("\r\n", "\n"):
        return ""
    return reanchor.offer(text, mutation.old, mutation.new)
