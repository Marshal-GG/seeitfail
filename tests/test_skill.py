"""The skill for coding agents keeps up with seeitfail: commands, spec format, runners."""

from __future__ import annotations

import json
import pathlib
import re
import struct

from seeitfail import cli, run, spec

from test_docs import NAMES

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugin"
SKILL = PLUGIN_ROOT / "skills" / "seeitfail" / "SKILL.md"
PLUGIN = PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
GUIDE = ROOT / "docs" / "01_guide" / "03_test_runners.md"


def skill_text() -> str:
    return SKILL.read_text(encoding="utf-8")


def frontmatter() -> dict[str, str]:
    """The fields between the skill's opening `---` lines, each on one line."""
    match = re.match(r"---\n(.*?)\n---\n", skill_text(), re.S)
    assert match, "SKILL.md does not start with frontmatter"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def section(heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", skill_text(), re.M | re.S)
    assert match, f"the skill has no section {heading!r}"
    return match.group(1)


def table_rows(text: str) -> list[list[str]]:
    """The body rows of the Markdown table in [text], cell by cell."""
    rows = [line for line in text.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows[2:]]


def fences(text: str) -> list[str]:
    """The bodies of the fenced code blocks in [text]."""
    return re.findall(r"^```[a-z]*\n(.*?)^```", text, re.M | re.S)


def code_spans(text: str) -> list[str]:
    """The inline code in [text]; fenced blocks are taken out first, so their backticks pair up."""
    return re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```", "", text, flags=re.M | re.S))


def subcommands() -> dict[str, set[str]]:
    """Each command of seeitfail's command line, with the options it takes."""
    parser = cli._parser()
    (choices,) = (action.choices for action in parser._actions if action.choices)
    return {name: set(sub._option_string_actions) for name, sub in choices.items()}


def test_the_skill_is_named_after_its_folder():
    name = frontmatter().get("name", "")
    folder = SKILL.parent.name
    assert name == folder, f"the skill is named {name!r}, its folder {folder!r}"
    # Agent Skills: lowercase letters, digits and single hyphens, at most 64 characters.
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) and len(name) <= 64


def test_the_description_fits_every_agent():
    description = frontmatter().get("description", "")
    # The open standard allows 1,024 characters; angle brackets are escaped in Claude Code's list.
    assert 0 < len(description) <= 1024, len(description)
    assert not set("<>") & set(description)
    assert len(frontmatter().get("compatibility", "")) <= 500


def test_every_command_in_the_skill_exists():
    commands = subcommands()
    seen = []
    for code in fences(skill_text()) + code_spans(skill_text()):
        for match in re.finditer(r"\bseeitfail ([a-z]+)((?: [^\n]*)?)", code):
            command, rest = match.groups()
            assert command in commands, f"the skill runs `seeitfail {command}`: no such command"
            for flag in re.findall(r"(?<!\S)(--[a-z-]+)", rest):
                assert flag in commands[command], f"`seeitfail {command}` has no option {flag}"
            seen.append(command)
    # The skill teaches all three that an agent needs.
    assert {"run", "check", "find"} <= set(seen), seen


def test_the_skill_never_has_the_agent_fetch_seeitfail():
    # Claude's plugin directory refuses a plugin that has the agent download and run a package
    # itself; the skill asks the user to install seeitfail instead.
    fetch = re.search(r"\b(?:uvx|pipx run|npx)\s+seeitfail\b", skill_text())
    assert not fetch, f"the skill fetches seeitfail: {fetch.group(0)!r}"
    assert "pipx install seeitfail" in skill_text(), (
        "the skill does not say how to install seeitfail"
    )


def test_the_example_spec_parses(tmp_path):
    blocks = [code for code in fences(skill_text()) if code.startswith("===")]
    assert blocks, "the skill shows no spec"
    for index, block in enumerate(blocks):
        path = tmp_path / f"example{index}.txt"
        path.write_text(block, encoding="utf-8")
        assert spec.load(path, root=tmp_path).mutations


def test_the_runner_lines_match_the_guide():
    # The skill repeats the guide's examples; a change to one has to reach the other.
    guide = GUIDE.read_text(encoding="utf-8")
    rows = table_rows(section("2. Write the spec"))
    assert rows, "the skill has no runner table"
    for runner, cmd, expect in rows:
        (command,) = code_spans(cmd)
        assert f"cmd: {command}\n" in guide, f"{runner}: `{command}` is not in the guide"
        for text in code_spans(expect):
            assert f"expect: {text}\n" in guide, f"{runner}: `{text}` is not in the guide"


def test_the_skill_has_a_line_for_every_runner():
    listed = [row[0] for row in table_rows(section("2. Write the spec"))]
    missing = [name for name in NAMES.values() if not any(name in cell for cell in listed)]
    assert not missing, f"the skill's runner table leaves out {missing}"


def test_the_skill_explains_every_verdict():
    explained = [row[0] for row in table_rows(section("4. Read the verdict"))]
    verdicts = [run.CAUGHT, run.MISSED, run.WRONG_REASON, run.SKIP, run.UNRESTORED]
    assert explained == verdicts, explained


def test_the_plugin_is_named_for_the_skill():
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    assert plugin["name"] == frontmatter()["name"]
    # The directory capitalises a name it is not given; seeitfail is written in lower case.
    assert plugin.get("displayName") == plugin["name"], plugin.get("displayName")


def test_the_plugin_links_into_this_repository_resolve():
    # The directory shows these links on the listing; one into this repository must reach a file,
    # and a heading when it names one.
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    base = "https://github.com/Marshal-GG/seeitfail/blob/main/"
    links = [plugin[key] for key in ("documentationUrl", "privacyPolicyUrl")]
    for link in links:
        assert link.startswith(base), link
        path, _, heading = link[len(base) :].partition("#")
        target = ROOT / path
        assert target.is_file(), f"{link}: no {path}"
        if heading:
            headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
            slugs = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in headings}
            assert heading in slugs, f"{link}: no heading #{heading} in {path}"


def test_the_marketplace_lists_this_plugin():
    marketplace = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    entries = [entry for entry in marketplace["plugins"] if entry["name"] == plugin["name"]]
    assert len(entries) == 1, marketplace["plugins"]
    # The plugin is a folder of its own, so the directory serves only what agents need.
    assert (ROOT / entries[0]["source"]).resolve() == PLUGIN_ROOT.resolve(), entries[0]["source"]


def test_the_plugin_folder_holds_only_what_the_directory_takes():
    # Claude's plugin directory takes Markdown, JSON and images from anyone, and scripts only from
    # verified organisations; a text file that starts with #! counts as a script.
    for path in PLUGIN_ROOT.rglob("*"):
        if not path.is_file():
            continue
        name = path.relative_to(PLUGIN_ROOT).as_posix()
        assert path.suffix in {".md", ".json", ".png"}, f"{name} is not Markdown, JSON or PNG"
        if path.suffix != ".png":
            assert not path.read_bytes().startswith(b"#!"), f"{name} starts like a script"
            assert path.stat().st_size <= 500 * 1024, f"{name} is over 500 KiB"


def test_the_icon_is_a_square_png_the_directory_takes():
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    icon = (PLUGIN_ROOT / plugin["icon"]).resolve()
    assert icon.is_file(), plugin["icon"]
    data = icon.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "the icon is not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    assert width == height and 512 <= width <= 2048, (width, height)
    assert len(data) < 2 * 1024 * 1024
