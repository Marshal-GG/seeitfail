"""The wiki is made from docs/: every doc a page, and every link one the wiki can follow."""

from __future__ import annotations

import importlib.util
import pathlib
import re
import urllib.parse

import pytest

_PATH = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "wiki.py"
_SPEC = importlib.util.spec_from_file_location("wiki", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
wiki = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(wiki)

ROOT = _PATH.parents[1]
REPOSITORY = "Marshal-GG/seeitfail"
_TARGET = re.compile(r"\]\(\s*<?([^)\s>]+)")


@pytest.fixture(scope="module")
def pages():
    return wiki.build(ROOT, REPOSITORY)


def _targets(text):
    """Each link target in [text], outside fenced code and code spans."""
    targets = []
    fenced = False
    for line in text.splitlines():
        if re.match(r" {0,3}(```|~~~)", line):
            fenced = not fenced
            continue
        if not fenced:
            targets += _TARGET.findall(re.sub(r"(`+).+?\1", "", line))
    return targets


def _tree(tmp_path, files):
    """A repository in [tmp_path] holding [files], with a pyproject.toml and a docs index."""
    files = {
        "pyproject.toml": '[project]\ndescription = "A tool."\n',
        "docs/README.md": "# Documentation\n\n| Read | To learn |\n|---|---|\n"
        "| [Guide](01_guide/01_guide.md) | How |\n",
        **files,
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_every_doc_is_a_page(pages):
    docs = [path for path in (ROOT / "docs").rglob("*.md") if path != ROOT / "docs" / "README.md"]
    titles = [path.read_text(encoding="utf-8").partition("\n")[0] for path in docs]
    assert all(title.startswith("# ") for title in titles)
    names = {wiki.page_name(title.removeprefix("# ")) for title in titles}
    assert set(pages) == names | {"Home", "_Sidebar", "_Footer"}


def test_every_link_in_the_wiki_leads_somewhere(pages):
    on_github = f"https://github.com/{REPOSITORY}/"
    for name, text in pages.items():
        for target in _targets(text):
            address = target.partition("#")[0]
            if not address or address.startswith(("http://", "mailto:")):
                continue
            if address.startswith(on_github):
                kind, main, path = address.removeprefix(on_github).partition("/main/")
                if main and kind in {"blob", "tree", "raw"}:
                    assert (ROOT / urllib.parse.unquote(path)).exists(), (name, target)
            elif not address.startswith("https://"):
                assert address in pages, (name, target)


def test_the_sidebar_lists_every_page(pages):
    listed = set(_targets(pages["_Sidebar"]))
    assert set(pages) - {"_Sidebar", "_Footer"} <= listed


def test_each_kind_of_link_is_turned_into_its_wiki_address(tmp_path):
    root = _tree(
        tmp_path,
        {
            "docs/01_guide/01_guide.md": "# The guide\n\n"
            "[Notes](../02_notes.md#setup), [the index](../README.md), [code](../../src/tool.py),\n"
            "[a folder](../../src), ![a picture](../assets/plan.png), [here](#here),\n"
            "[the site](https://example.com), [the root](/src/tool.py), [the top](../../).\n\n"
            "[the notes]: ../02_notes.md\n",
            "docs/02_notes.md": "# Notes\n\nText.\n",
            "docs/assets/plan.png": "",
            "src/tool.py": "",
        },
    )
    (root / "docs" / "README.md").write_text(
        "# Documentation\n\n| Read | To learn |\n|---|---|\n"
        "| [The guide](01_guide/01_guide.md) | How |\n| [Notes](02_notes.md) | Why |\n",
        encoding="utf-8",
    )
    github = "https://github.com/owner/tool"
    pages = wiki.build(root, "owner/tool")
    assert pages["The-guide"] == (
        "[Notes](Notes#setup), [the index](Home), "
        f"[code]({github}/blob/main/src/tool.py),\n"
        f"[a folder]({github}/tree/main/src), ![a picture]({github}/raw/main/docs/assets/plan.png),"
        " [here](#here),\n"
        f"[the site](https://example.com), [the root]({github}/blob/main/src/tool.py),"
        f" [the top]({github}).\n\n"
        "[the notes]: Notes\n"
    )
    assert pages["Home"].startswith("A tool.\n\n| Read | To learn |")
    assert "| [The guide](The-guide) | How |" in pages["Home"]
    assert pages["_Sidebar"] == "**[Home](Home)**\n\n- [The guide](The-guide)\n- [Notes](Notes)\n"
    assert "https://github.com/owner/tool/tree/main/docs" in pages["_Footer"]


def test_links_in_code_are_left_as_they_are(tmp_path):
    root = _tree(
        tmp_path,
        {
            "docs/01_guide/01_guide.md": "# Guide\n\nWrite `[text](gone.md)` for a link.\n\n"
            "```markdown\n[text](gone.md)\n```\n",
        },
    )
    page = wiki.build(root, "owner/tool")["Guide"]
    assert page.count("[text](gone.md)") == 2


def test_a_link_to_a_file_that_does_not_exist_stops_the_build(tmp_path):
    root = _tree(tmp_path, {"docs/01_guide/01_guide.md": "# Guide\n\nSee [notes](notes.md).\n"})
    with pytest.raises(wiki.WikiError, match=r"notes\.md"):
        wiki.build(root, "owner/tool")


def test_a_link_that_leaves_the_repository_stops_the_build(tmp_path):
    root = _tree(tmp_path, {"docs/01_guide/01_guide.md": "# Guide\n\nSee [x](../../../x.md).\n"})
    with pytest.raises(wiki.WikiError, match="leaves the repository"):
        wiki.build(root, "owner/tool")


def test_a_doc_the_index_leaves_out_stops_the_build(tmp_path):
    root = _tree(
        tmp_path,
        {
            "docs/01_guide/01_guide.md": "# Guide\n\nText.\n",
            "docs/02_notes.md": "# Notes\n\nText.\n",
        },
    )
    with pytest.raises(wiki.WikiError, match="does not list Notes"):
        wiki.build(root, "owner/tool")


def test_a_title_no_page_can_be_named_by_is_refused():
    assert wiki.page_name("When code moves") == "When-code-moves"
    with pytest.raises(wiki.WikiError):
        wiki.page_name("Notes: version 2")


def test_the_pages_are_written_with_unix_line_endings(tmp_path):
    wiki.write({"Home": "One.\nTwo.\n"}, tmp_path / "out")
    assert (tmp_path / "out" / "Home.md").read_bytes() == b"One.\nTwo.\n"
