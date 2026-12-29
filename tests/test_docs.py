"""The docs keep up with the code: every runner listed, and the action pinned to the release."""

from __future__ import annotations

import pathlib
import re

from seeitfail import breaks, runners

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
GUIDE = ROOT / "docs" / "01_guide" / "03_test_runners.md"
CI_GUIDE = ROOT / "docs" / "01_guide" / "04_continuous_integration.md"
CHANGELOG = ROOT / "CHANGELOG.md"
SUGGEST_GUIDE = ROOT / "docs" / "01_guide" / "09_weak_tests_in_a_change.md"

# What each runner is called in the README and in the guide's headings.
NAMES = {
    runners.PYTEST: "pytest",
    runners.UNITTEST: "python -m unittest",
    runners.JEST: "Jest",
    runners.VITEST: "Vitest",
    runners.NODE: "node --test",
    runners.BUN: "bun test",
    runners.GO: "go test",
    runners.CARGO: "cargo test",
    runners.RSPEC: "RSpec",
    runners.FLUTTER: "flutter test",
    runners.DART: "dart test",
    runners.GRADLE: "Gradle",
    runners.MAVEN: "Maven",
    runners.DOTNET: "dotnet test",
    runners.SWIFT: "swift test",
    runners.PHPUNIT: "PHPUnit",
}


# What the guide calls the language of each kind of file that suggest reads.
LANGUAGES = {
    "Python": ".py .pyw",
    "JavaScript": ".js .mjs .cjs .jsx",
    "TypeScript": ".ts .mts .cts .tsx",
    "Go": ".go",
    "Rust": ".rs",
    "Java": ".java",
    "Kotlin": ".kt .kts",
    "C#": ".cs",
    "Swift": ".swift",
    "Dart": ".dart",
    "Ruby": ".rb",
    "PHP": ".php",
    "C": ".c .h",
    "C++": ".cc .cpp .cxx .hh .hpp",
}


def known_runners() -> set[str]:
    """Every runner seeitfail knows something about."""
    return set(runners._FAILURE_LINE) | set(runners._COMPILE_ERROR) | set(runners.DEFAULT_REPORTS)


def section(text: str, heading: str) -> str:
    """The body of the Markdown section under [heading], up to the next heading of its level."""
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no section {heading!r}"
    return match.group(1)


def test_every_runner_has_a_name_for_the_docs():
    assert known_runners() <= set(NAMES), known_runners() - set(NAMES)


def test_the_readme_lists_every_runner():
    # The list's own lines: the section's prose names runners too, and must not stand in for them.
    listed = [
        line
        for line in section(README.read_text(encoding="utf-8"), "Test runners").splitlines()
        if line.startswith("- ")
    ]
    missing = [
        NAMES[r] for r in sorted(known_runners()) if not any(NAMES[r] in line for line in listed)
    ]
    assert not missing, f"the README's Test runners list leaves out {missing}"


def test_the_guide_has_a_section_for_every_runner():
    headings = re.findall(r"^## (.+)$", GUIDE.read_text(encoding="utf-8"), re.M)
    missing = [
        NAMES[r] for r in sorted(known_runners()) if not any(NAMES[r] in h for h in headings)
    ]
    assert not missing, f"the test runners guide has no section for {missing}"


def test_the_action_is_pinned_to_the_latest_release():
    released = re.findall(r"^## (\d{4}\.\d+\.\d+) \(", CHANGELOG.read_text(encoding="utf-8"), re.M)
    assert released, "the changelog names no release"
    latest = released[0]
    for path in (README, CI_GUIDE):
        text = path.read_text(encoding="utf-8")
        pins = re.findall(r"(?:seeitfail@v|rev: v)(\d{4}\.\d+\.\d+)", text)
        assert pins, f"{path.name} pins no version"
        stale = sorted(set(pins) - {latest})
        assert not stale, f"{path.name} pins {stale}, not the latest release {latest}"


def test_the_guide_names_every_language_suggest_reads():
    suffixes = {suffix for group in LANGUAGES.values() for suffix in group.split()}
    assert suffixes == set(breaks._LANGUAGES)
    text = " ".join(SUGGEST_GUIDE.read_text(encoding="utf-8").split())
    names = list(LANGUAGES)
    assert f"It reads {', '.join(names[:-1])} and {names[-1]}." in text
    changelog = " ".join(CHANGELOG.read_text(encoding="utf-8").split())
    assert f"in {len(names)} languages" in changelog
