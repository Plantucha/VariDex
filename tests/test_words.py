# SPDX-License-Identifier: Apache-2.0
"""Each writing rule turns red on its planted sentence and stays green beside it."""

import pytest

import words

MANY = " ".join(["word"] * 19)


def rules(text: str) -> list[str]:
    """Return the names of the rules that a text breaks."""
    return [found.rule for found in words.findings(text)]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("The file is opened by the tool.", "passive"),
        ("The file was quickly written.", "passive"),
        ("The door is unlocked.", "passive"),
        (f"- Two {MANY}.", "ok"),
        (f"- One two {MANY}.", "long-sentence"),
        (f"Run {MANY} now.", "long-sentence"),
        (f"One {MANY} a b c d e.", "ok"),
        (f"One {MANY} a b c d e f.", "long-sentence"),
        ("Open the file and read it.", "two-imperatives"),
        ("Write new files; replace the old ones.", "two-imperatives"),
        ("The reading of the file is slow.", "verb-noun"),
        ("The value is missing.", "retired-term"),
        ("A. " * 6, "ok"),
        ("A. " * 7, "long-paragraph"),
        ("One. Two. Three. Four.\nFive. Six. Seven.", "long-paragraph"),
        ("One. Two. Three. Four.\n\nFive. Six. Seven.", "ok"),
    ],
)
def test_rule(text: str, rule: str) -> None:
    """One sentence breaks one rule, and the limit itself is no fault."""
    assert rules(text) == ([] if rule == "ok" else [rule])


@pytest.mark.parametrize(
    "text",
    [
        "The check is red.",
        "The list is unchanged.",
        "The finding is clear.",
        "The tool opens the file and read access ends.",
        "# The file is opened",
        "| The file is opened |",
        "> The file is opened.",
        "```\nThe file is opened.\n```",
        "Text:\n\n    The file is opened.",
        "---\nnote: It is opened.\n---\nGood.",
        "The tool reads `the file is opened` here.",
        "It is opened, see https://example.org/a",
    ],
)
def test_no_finding(text: str) -> None:
    """A state, a noun, and text that is no prose give no finding."""
    assert rules(text) == []


def test_line_of_a_finding() -> None:
    """A finding names its line, also after a block of code and below an item."""
    text = "- Good.\n\n    It is opened.\n\n```\nx\n```\n\nIt is closed."
    assert [found.line for found in words.findings(text)] == [3, 9]


def test_sentence_ends_inside_bold_text() -> None:
    """A sentence ends also before the closing signs of bold text."""
    assert words.sentences("**One.** Two? (Three.) 4 e.g. five") == [
        "**One.**",
        "Two?",
        "(Three.)",
        "4 e.g. five",
    ]


def test_page_texts() -> None:
    """Each text has its name, also in a table or a list. A number is no text."""
    toml = 'a = "x"\nn = 1\n[b]\nc = ["y", "z"]\n'
    assert words.page_texts(toml) == {"a": "x", "b.c.1": "y", "b.c.2": "z"}


@pytest.mark.parametrize(
    "text",
    [
        "The file is\nopened by the tool.",
        "# The file is opened",
        "> The file is opened.",
        "The file is opened, see https://example.org/a",
        "- The file is opened",
        "| The file is opened |",
        "    The file is opened.",
        "```\nThe file is opened.\n```",
        "The tool reads `the file is opened` here.",
        "---\nThe file is opened.\n---",
    ],
)
def test_page_text_has_no_skip(text: str) -> None:
    """A text of the page is always prose, also where Markdown has another meaning."""
    assert [found.rule for found in words.page_findings(text)] == ["passive"]


def test_page_text_is_one_paragraph() -> None:
    """The limit of sentences counts over empty lines too, and six are no fault."""
    assert words.page_findings("One.\n\n" * 6) == []
    found = words.page_findings("One.\n\n" * 7)
    assert [one.rule for one in found] == ["long-paragraph"]


def test_line_with_no_text() -> None:
    """A link with no words gives no sentence, and the next line keeps its number."""
    lines = list(words.prose("[](a.md)\nIt is opened."))
    assert [(line.number, line.text) for line in lines] == [(2, "It is opened.")]
