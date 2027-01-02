# Copyright 2026 Michal Planicka
# SPDX-License-Identifier: Apache-2.0
"""The writing rules, checked line by line. The rules come from ASD-STE100, Issue 8.

This is the Python form of `tools/ste-lint.mjs` of Tepna, with the same rules and the
same skips. Three words are new here: "red" is a color, and "finding" and "splicing" are
nouns. It reads Markdown line by line, so a sentence over two lines counts as two parts.
A text of the page is always prose, so it counts as one piece without a skip.
It copies no word list of ASD. The retired words below are our own.
"""

import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass

WORDS_IN_A_STEP, WORDS_IN_A_SENTENCE, SENTENCES_IN_A_PARAGRAPH = 20, 25, 6
RETIRED = {
    "missing": "absent",
    "proxy": "measured value",
    "composite": "derived value",
    "bails": "refuses",
    "gives up": "refuses",
}
# Words that look like a passive verb, and words with "-ing" that are plain nouns.
NO_PASSIVE = frozenset(
    "red green open then when often even ten seven eleven between screen token oxygen"
    " hyphen sudden golden".split()
)
NOUNS = frozenset(
    "sibling ceiling morning evening meaning warning nothing something anything"
    " everything thing string during splicing finding".split()
)

VERBS = (
    "run read add use set check make write open close do keep put give take send build"
    " fix remove replace escape verify measure report stop start"
).split()
ORDER = re.compile(
    rf"(?:{'|'.join(verb.capitalize() for verb in [*VERBS, 'never', 'always'])})\b"
)
SECOND_ORDER = re.compile(rf"(?:\band\b|\bthen\b|;|,)\s+(?:{'|'.join(VERBS)})\b")
PASSIVE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:\w+ly\s+)?([a-z]+(?:ed|en))\b"
)
# "Unchanged" is a state. These verbs start with the same letters and name an action.
UN_VERB = re.compile(
    "un(?:block|lock|pack|load|mount|wrap|install|stage|do|set|pin|link|zip|register"
    "|subscribe|ify)"
)
VERB_NOUN = re.compile(
    r"\b(?i:the|a|an|this|its|their)\s+([a-z][a-z-]{3,}ing)"
    r"(?=\s+(?i:of|is|was|has|had)\b|[,.;:)])"
)
END = re.compile(r"[.!?][*_`\"')\]]*(\s+)(?=[A-Z(§`\"'0-9])")
ITEM = re.compile(r"\s*(?:[-*+]|\d+\.)\s")
FENCE = re.compile(r"\s*(?:```|~~~)")
# A table row, a quote, a head, a comment, a footnote.
NO_PROSE = re.compile(r"\s*(?:\||>|#|<!--|--!?>|\[\^)")
CITATION = re.compile(r"\bdoi:|https?://\S+\s*$", re.IGNORECASE)
# The spaces before a line of code, before one in a list, and before a part of an item.
CODE, ITEM_CODE, IN_ITEM = 4, 8, 2
SHORT_CITATION = 14


@dataclass(frozen=True)
class Line:
    """One line of prose. A step is an item of a list."""

    number: int
    text: str
    step: bool


@dataclass(frozen=True)
class Finding:
    """One place that breaks a rule."""

    line: int
    rule: str
    detail: str


def plain(line: str) -> str:
    """Give a line without the parts that are names: code, addresses and links."""
    line = re.sub(r"`[^`]*`", "CODE", line)
    line = re.sub(r"https?://\S+", "URL", line)
    line = re.sub(r"\[\[[^\]]*\]\]", "LINK", line)
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line).strip()


def prose(text: str) -> Iterator[Line]:
    """Give the lines of a Markdown text that the rules read."""
    lines = text.split("\n")
    # The head of a file between two lines `---` is data.
    front = lines.index("---", 1) if lines[0] == "---" and "---" in lines[1:] else -1
    fence = in_list = False
    for at, raw in enumerate(lines):
        if at <= front:
            continue
        if FENCE.match(raw):
            fence = not fence
            continue
        if fence or not raw.strip():
            continue
        spaces = raw.expandtabs(4)
        indent = len(spaces) - len(spaces.lstrip())
        after_blank = at in (0, front + 1) or not lines[at - 1].strip()
        step = ITEM.match(raw) is not None
        code = after_blank and indent >= (ITEM_CODE if in_list else CODE)
        in_list = step or (in_list and not (indent < IN_ITEM and after_blank))
        citation = CITATION.search(raw) and len(raw.split()) < SHORT_CITATION
        if code or citation or NO_PROSE.match(raw):
            continue
        if text_of_line := plain(raw):
            yield Line(at + 1, text_of_line, step)


def sentences(text: str) -> list[str]:
    """Cut a text after each end of a sentence, also inside bold text or a quote."""
    parts, start = [], 0
    for end in END.finditer(text):
        parts.append(text[start : end.start(1)])
        start = end.end()
    return [part.strip() for part in [*parts, text[start:]] if part.strip()]


def _passive(sentence: str) -> str | None:
    for found in PASSIVE.finditer(sentence):
        word = found[1]
        state = word.startswith("un") and not UN_VERB.match(word)
        if word not in NO_PASSIVE and not state:
            return found[0]
    return None


def _sentence(sentence: str, *, step: bool) -> Iterator[tuple[str, str]]:
    """Give each rule that one sentence breaks."""
    order = ORDER.match(sentence) is not None
    words = re.sub("[—·|]", " ", sentence).split()
    count = sum(re.search("[A-Za-z0-9]", word) is not None for word in words)
    limit = WORDS_IN_A_STEP if step or order else WORDS_IN_A_SENTENCE
    if count > limit:
        yield "long-sentence", f"{count} words, limit {limit}"
    if passive := _passive(sentence):
        yield "passive", f'"{passive}"'
    if order and (second := SECOND_ORDER.search(sentence)):
        yield "two-imperatives", f'"{second[0].strip()}"'
    for found in VERB_NOUN.finditer(sentence):
        if found[1] not in NOUNS:
            yield "verb-noun", f'"{found[1]}"'
    for retired, approved in RETIRED.items():
        if re.search(rf"\b{retired}\b", sentence, re.IGNORECASE):
            yield "retired-term", f'"{retired}", use "{approved}"'


def _paragraphs(lines: list[Line]) -> Iterator[list[Line]]:
    """Give the lines that stand together. An item of a list ends a paragraph."""
    now: list[Line] = []
    last = -1
    for line in lines:
        if line.step or line.number != last + 1:
            yield now
            now = []
        if not line.step:
            now.append(line)
        last = line.number
    yield now


def findings(text: str) -> list[Finding]:
    """Read one Markdown text with each rule."""
    lines = list(prose(text))
    found = [
        Finding(line.number, rule, detail)
        for line in lines
        for sentence in sentences(line.text)
        for rule, detail in _sentence(sentence, step=line.step)
    ]
    for part in _paragraphs(lines):
        count = len(sentences(" ".join(line.text for line in part)))
        if count > SENTENCES_IN_A_PARAGRAPH:
            limit = f"{count} sentences, limit {SENTENCES_IN_A_PARAGRAPH}"
            found.append(Finding(part[0].number, "long-paragraph", limit))
    return found


def page_findings(text: str) -> list[Finding]:
    """Read one text of the page as one piece of prose, without a skip."""
    parts = sentences(text)
    found = [
        Finding(1, rule, detail)
        for sentence in parts
        for rule, detail in _sentence(sentence, step=False)
    ]
    if len(parts) > SENTENCES_IN_A_PARAGRAPH:
        limit = f"{len(parts)} sentences, limit {SENTENCES_IN_A_PARAGRAPH}"
        found.append(Finding(1, "long-paragraph", limit))
    return found


def page_texts(toml: str) -> dict[str, str]:
    """Give each text of the page by its name. A text can stand in a table of texts."""

    def walk(name: str, value: object) -> Iterator[tuple[str, str]]:
        if isinstance(value, dict):
            for key, below in value.items():
                yield from walk(f"{name}.{key}" if name else key, below)
        elif isinstance(value, list):
            for at, below in enumerate(value, 1):
                yield from walk(f"{name}.{at}", below)
        elif isinstance(value, str):
            yield name, value

    return dict(walk("", tomllib.loads(toml)))
