# SPDX-License-Identifier: Apache-2.0
"""The tool finds each text that a person reads in a file of code."""

import pytest

import code_texts

PYTHON = '''"""The head of the file.

It has a second
paragraph.

    a line of code

Args:
    one: The first value
        goes on here.
    two: The second value.
- an item
"""
import re  # alone after code

# A comment
# over two lines.
NAMES = "one two three four".split()
SHORT = "two words"


class Made:
    """A class."""

    def work(self) -> str:
        """Work."""
        raise ValueError(f"the value {self} is wrong" + str(self))


QUERY = """SELECT a FROM b
-- a comment of SQL
"""
SUM = 1 + 2
'''


def _texts(source: str, *, strings: bool) -> list[tuple[int, str, str]]:
    found = code_texts.python_texts(source, strings=strings)
    return [(one.line, one.kind, one.text) for one in found]


def test_python() -> None:
    """Each text has its line, its kind and its words in one piece."""
    texts = _texts(PYTHON, strings=True)
    assert texts == [
        (1, "docstring", "The head of the file."),
        (3, "docstring", "It has a second paragraph."),
        (9, "docstring", "one: The first value goes on here."),
        (11, "docstring", "two: The second value."),
        (12, "docstring", "- an item"),
        (14, "comment", "alone after code"),
        (16, "comment", "A comment over two lines."),
        (23, "docstring", "A class."),
        (26, "docstring", "Work."),
        (27, "text", "the value CODE is wrongCODE"),
        (30, "comment", "a comment of SQL"),
    ]
    kinds = {kind for _, kind, _ in _texts(PYTHON, strings=False)}
    assert kinds == {"docstring", "comment"}


@pytest.mark.parametrize(
    "note",
    ["noqa: S105", "type: ignore[x]", "biome-ignore lint: no", "------", "!/bin/sh"],
)
def test_a_note_for_a_tool_is_no_prose(note: str) -> None:
    """It also ends the comment before it."""
    source = f"# One line\n# {note}\n# another line\n"
    assert _texts(source, strings=False) == [
        (1, "comment", "One line"),
        (3, "comment", "another line"),
    ]


def test_comments_after_code_stand_alone() -> None:
    """Two notes beside two lines of code are two texts."""
    assert _texts("a = 1  # one\nb = 2  # two\n", strings=False) == [
        (1, "comment", "one"),
        (2, "comment", "two"),
    ]


@pytest.mark.parametrize(
    ("name", "source", "texts"),
    [
        ("a.toml", "# One\n# text.\na = 1 # two\nb = 'x#y'\n", ["One text.", "two"]),
        ("a.sh", "#!/bin/sh\n# One.\n\n# Two.\n", ["One.", "Two."]),
        ("a.js", "// One\n// text.\nx(); // two\n", ["One text.", "two"]),
        ("a.css", "/* One\n * text. */\n#id { color: red }\n", ["One text."]),
        ("a.html", '<!-- One. -->\n<a href="http://a.b">\n', ["One."]),
        ("tests/a.py", "x = 'a text of data'\n", []),
        ("tools/a.py", "x = 'a text for people'\n", ["a text for people"]),
    ],
)
def test_each_form_of_a_comment(name: str, source: str, texts: list[str]) -> None:
    """The end of the file name decides the form. An address is no comment."""
    assert [one.text for one in code_texts.file_texts(name, source)] == texts


def test_a_message() -> None:
    """The title, a paragraph and each item stand alone."""
    message = "Title\n\nOne\ntext.\n- an item\n  goes on\n- two\n"
    found = [(one.line, one.text) for one in code_texts.message_texts(message)]
    assert found == [
        (1, "Title"),
        (3, "One text."),
        (5, "- an item goes on"),
        (7, "- two"),
    ]
