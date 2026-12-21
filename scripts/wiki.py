"""Make the GitHub wiki's pages from docs/.

The wiki is a copy of the docs, never a second place to write them.  Each doc in docs/ becomes
one page, named by its title, and the docs index, docs/README.md, becomes the home page under
the package's one-line description; the sidebar lists the pages in the index's order.  A link
between docs becomes a link between pages, and a link to anything else in the repository a link
to it on GitHub.  A link to a file that does not exist, a doc the index leaves out, or a title a
page cannot be named by stops the build, so a broken wiki is never published.

The Wiki workflow runs this on every push to main that changes docs/, then pushes the pages to
the wiki's own repository.

    python scripts/wiki.py <owner>/<name> <folder>   write the pages into <folder>
"""

from __future__ import annotations

import argparse
import pathlib
import posixpath
import re
import sys
import tomllib
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]

FOOTER = (
    "These pages are made from the [docs folder](https://github.com/{repository}/tree/main/docs)"
    " each time it changes. To change a page, edit its file there.\n"
)

_TITLE = re.compile(r"# (?P<title>[^\n]+)\n+")
_PAGE_TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]*")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_CODE = re.compile(r"(`+).+?\1")
_TARGET = re.compile(r"(\]\(\s*)(<[^>\n]+>|[^)\s]+)")
# A footnote, such as "[^1]: Some text", is not a link definition.
_REFERENCE = re.compile(r" {0,3}\[(?!\^)[^\]\n]+\]:\s*")
_REFERENCE_TARGET = re.compile(r"<[^>\n]+>|\S+")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_INDEX_ROW = re.compile(r"\|\s*\[(?P<text>[^\]]+)\]\((?P<target>[^)\s]+)\)")
_IMAGES = frozenset({".gif", ".jpeg", ".jpg", ".png", ".svg", ".webp"})


class WikiError(Exception):
    """A doc the wiki cannot be made from."""


def page_name(title: str) -> str:
    """The page a doc titled [title] becomes: the title with hyphens for its spaces."""
    if not _PAGE_TITLE.fullmatch(title):
        raise WikiError(f'"{title}" cannot name a page: use letters, digits, spaces and hyphens')
    return title.replace(" ", "-")


def build(root: pathlib.Path, repository: str) -> dict[str, str]:
    """Every page of the wiki made from [root]'s docs/, by page name."""
    index = (root / "docs" / "README.md").read_text(encoding="utf-8")
    names: dict[str, str] = {}
    bodies: dict[str, str] = {}
    for path in sorted((root / "docs").rglob("*.md")):
        source = path.relative_to(root).as_posix()
        if source == "docs/README.md":
            continue
        text = path.read_text(encoding="utf-8")
        title = _TITLE.match(text)
        if not title:
            raise WikiError(f"{source} does not start with a '# ' title")
        name = page_name(title["title"])
        if name in names.values() or name == "Home":
            raise WikiError(f"{source} would be a second page named {name}")
        names[source] = name
        bodies[name] = text[title.end() :]
    link = _Links(root, repository, names)
    heading = _TITLE.match(index)
    index = index[heading.end() :] if heading else index
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pages = {"Home": project["description"] + "\n\n" + link.text(index, "docs")}
    for source, name in names.items():
        pages[name] = link.text(bodies[name], posixpath.dirname(source))
    rows = [_INDEX_ROW.match(line) for line in index.splitlines()]
    entries = [(row["text"], link.address(row["target"], "docs")) for row in rows if row]
    left_out = sorted(set(names.values()) - {address for _, address in entries})
    if left_out:
        raise WikiError(f"docs/README.md does not list {', '.join(left_out)}")
    pages["_Sidebar"] = "**[Home](Home)**\n\n" + "".join(
        f"- [{text}]({address})\n" for text, address in entries
    )
    pages["_Footer"] = FOOTER.format(repository=repository)
    return pages


class _Links:
    """Turns the link targets in docs into addresses the wiki can follow."""

    def __init__(self, root: pathlib.Path, repository: str, names: dict[str, str]) -> None:
        self.root = root
        self.repository = repository
        self.names = names

    def text(self, text: str, folder: str) -> str:
        """[text] from a doc in [folder], each link target outside code made a wiki address."""
        lines = []
        fence = ""
        for line in text.splitlines(keepends=True):
            marker = line.strip()
            if fence:
                if marker.startswith(fence) and set(marker) == {fence[0]}:
                    fence = ""
                lines.append(line)
                continue
            opening = _FENCE.match(line)
            if opening:
                fence = opening.group(1)
                lines.append(line)
                continue
            lines.append(self._line(line, folder))
        return "".join(lines)

    def _line(self, line: str, folder: str) -> str:
        reference = _REFERENCE.match(line)
        if reference:
            target = _REFERENCE_TARGET.match(line, reference.end())
            if target:
                address = self._bracketed(target.group(0), folder)
                return line[: target.start()] + address + line[target.end() :]
        pieces = []
        last = 0
        for code in _CODE.finditer(line):
            pieces.append(self._prose(line[last : code.start()], folder))
            pieces.append(code.group(0))
            last = code.end()
        pieces.append(self._prose(line[last:], folder))
        return "".join(pieces)

    def _prose(self, prose: str, folder: str) -> str:
        return _TARGET.sub(
            lambda match: match.group(1) + self._bracketed(match.group(2), folder), prose
        )

    def _bracketed(self, target: str, folder: str) -> str:
        if target.startswith("<") and target.endswith(">"):
            return "<" + self.address(target[1:-1], folder) + ">"
        return self.address(target, folder)

    def address(self, target: str, folder: str) -> str:
        """Where a link written in [folder] to [target] leads in the wiki, or on GitHub."""
        if target.startswith("#") or _SCHEME.match(target):
            return target
        path, mark, anchor = target.partition("#")
        path = urllib.parse.unquote(path.partition("?")[0])
        if path.startswith("/"):
            resolved = posixpath.normpath(path.lstrip("/"))
        else:
            resolved = posixpath.normpath(posixpath.join(folder, path))
        anchor = mark + anchor
        if resolved == "docs/README.md":
            return "Home" + anchor
        if resolved in self.names:
            return self.names[resolved] + anchor
        github = f"https://github.com/{self.repository}"
        if resolved == ".":
            return github + anchor
        if resolved == ".." or resolved.startswith("../"):
            raise WikiError(f"a link to {target} in {folder} leaves the repository")
        full = self.root / resolved
        quoted = urllib.parse.quote(resolved)
        if full.is_dir():
            return f"{github}/tree/main/{quoted}{anchor}"
        if full.is_file():
            kind = "raw" if posixpath.splitext(resolved)[1].lower() in _IMAGES else "blob"
            return f"{github}/{kind}/main/{quoted}{anchor}"
        raise WikiError(f"a link to {target} in {folder} leads to {resolved}, which does not exist")


def write(pages: dict[str, str], folder: pathlib.Path) -> None:
    """Write each page into [folder] as <name>.md, with Unix line endings."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in pages.items():
        (folder / f"{name}.md").write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make the GitHub wiki's pages from docs/.")
    parser.add_argument("repository", help="the repository on GitHub, as owner/name")
    parser.add_argument("folder", type=pathlib.Path, help="the folder to write the pages into")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repository):
        parser.error(f"{args.repository} is not owner/name")
    try:
        pages = build(ROOT, args.repository)
    except WikiError as error:
        print(f"wiki: {error}", file=sys.stderr)
        return 1
    write(pages, args.folder)
    print(f"{len(pages)} pages written to {args.folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
