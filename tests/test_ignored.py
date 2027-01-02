# SPDX-License-Identifier: Apache-2.0
"""The number of lines that turn a rule off for one place stands here.

A new line of this kind needs a change of its number. The text of that pull request
gives the reason.
"""

import re
from collections import Counter
from pathlib import Path

import checks

ROOT = Path(__file__).resolve().parents[1]
# The marks stand in two parts, so that this file holds none of them.
MARKS = {
    "ruff, one line": "# no" + "qa",
    "ruff, one file": "# ruff: " + "|# flake8: ",
    "mypy, one line": "# type: " + "ignore",
    "mypy, one file": "# mypy: ",
    "black": "# fmt: ",
    "coverage": "pragma: " + "no",
    "biome": "biome-" + "ignore",
    "zizmor": "# zizmor: " + "ignore",
    # ShellCheck obeys this key at each place of its line, also after another key.
    "shellcheck": "disable" + "=",
    # Black obeys the first one, and the import rule of Ruff obeys the second one.
    "yapf": "# yapf: ",
    "isort": "# isort: ",
}
COUNTS = {
    "ruff, one line": 40,
    "ruff, one file": 0,
    "mypy, one line": 11,
    "mypy, one file": 0,
    "black": 6,
    "coverage": 2,
    "biome": 3,
    "zizmor": 0,
    # The one line is a planted fault in `tests/test_gates.py`.
    "shellcheck": 1,
    "yapf": 0,
    "isort": 0,
}


def _count(texts: dict[str, str]) -> Counter[str]:
    """Count the lines with each mark."""
    found: Counter[str] = Counter()
    for text in texts.values():
        for line in text.splitlines():
            squeezed = re.sub(r"#\s*", "# ", re.sub(r":\s*", ": ", line))
            for name, mark in MARKS.items():
                found[name] += re.search(mark, squeezed, re.IGNORECASE) is not None
    return found


def test_the_number_of_ignore_lines() -> None:
    """Each kind has its exact number in the whole repository."""
    texts = {
        name: (ROOT / name).read_text(encoding="utf-8")
        for name in checks.files()
        if name != "tests/test_ignored.py"
    }
    assert _count(texts) == Counter(COUNTS)


def test_each_mark_counts() -> None:
    """The count sees each form, also with other spaces."""
    for name, mark in MARKS.items():
        for form in mark.split("|"):
            assert _count({"a": f"one = 1  {form}"})[name] == 1, form
            assert _count({"a": form.replace("# ", "#").replace(": ", ":")})[name] == 1
