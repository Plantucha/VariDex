# Copyright 2026 Michal Planicka
# SPDX-License-Identifier: Apache-2.0
"""Find the prose in a file of code: comments, docstrings, error texts and help texts.

A comment over more lines is one text, so a long sentence over two lines is found too.
A part of an f-string that the program fills in counts as one word.
"""

import ast
import io
import re
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass

WITH_DOCSTRING = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
PROSE_WORDS = 3
# The words of SQL stand in capitals. A head of a table starts with its own sign.
NO_PROSE = re.compile(r"^\s*#|\b(?:SELECT|FROM|WHERE|AS|BY|FILTER|CREATE|COPY)\b")
# A note for a tool, or a line that only draws: nobody reads it as a sentence.
TOOL_NOTE = re.compile(
    r"\s*(?:!|noqa\b|type: ignore|shellcheck |biome-ignore|SPDX-|Copyright |zizmor:"
    r"|[-=\s]*$)"
)
# The head of a part of a docstring in the form of Google, and an entry below it.
PART_HEAD = re.compile(r"(?:Args|Returns|Raises|Yields|Attributes|Note|Example):$")
ENTRY = re.compile(r"\*{0,2}\w+: ")
ITEM = re.compile(r"(?:[-*+]|\d+\.)\s")
# A comment starts a line or stands after a space, so an address is no comment.
HASH = re.compile(r"(?m:(?:^|(?<=\s))#(?!!)#*(.*)$)")
SLASHES = re.compile(
    r"(?<!\S)/\*((?s:.*?))\*/|<!--((?s:.*?))-->|(?m:(?:^|(?<=\s))//(.*)$)"
)
CODE = 4
PAGE_ENDINGS = (".js", ".jsonc", ".css", ".html")
SQL_COMMENT = re.compile(r"(?m:^\s*-- (.*)$)")


@dataclass(frozen=True)
class CodeText:
    """One text in a file of code."""

    line: int
    kind: str
    text: str


def _blocks(lines: list[tuple[int, str]], kind: str) -> Iterator[CodeText]:
    """Join lines to paragraphs. An item and an entry each start a new one."""
    held: list[str] = []
    start = 0
    entries = False
    for number, raw in [*lines, (0, "")]:
        line = raw.strip()
        head = PART_HEAD.match(line) is not None
        entries = head or (entries and not (line and raw == raw.lstrip()))
        code = raw.startswith(" " * CODE) and not entries
        new = ITEM.match(line) or (entries and ENTRY.match(line))
        if held and (not line or head or new or code):
            yield CodeText(start, kind, " ".join(held))
            held = []
        if line and not head and not code:
            start = start if held else number
            held.append(line)


def _docstrings(tree: ast.AST) -> Iterator[CodeText]:
    for node in ast.walk(tree):
        if isinstance(node, WITH_DOCSTRING) and (text := ast.get_docstring(node)):
            lines = enumerate(text.split("\n"), node.body[0].lineno)
            yield from _blocks(list(lines), "docstring")


def _joined(node: ast.AST) -> str | None:
    """Give the text of a string, with one word for each part that the code fills in."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(_joined(part) or "CODE" for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return (_joined(node.left) or "CODE") + (_joined(node.right) or "CODE")
    return None


def _strings(tree: ast.AST) -> Iterator[CodeText]:
    """Give each other string that reads as prose. A list of names is no prose."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, WITH_DOCSTRING)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    waiting = [tree]
    while waiting:
        node = waiting.pop()
        if id(node) in docstrings:
            continue
        text = _joined(node)
        if text is None:
            names = isinstance(node, ast.Attribute) and node.attr == "split"
            waiting += [] if names else ast.iter_child_nodes(node)
        elif NO_PROSE.search(text):
            for comment in SQL_COMMENT.findall(text):
                yield CodeText(getattr(node, "lineno", 1), "comment", comment)
        elif len(text.split()) >= PROSE_WORDS:
            yield CodeText(getattr(node, "lineno", 1), "text", " ".join(text.split()))


def _comments(found: list[tuple[int, str, bool]]) -> Iterator[CodeText]:
    """Join the comments of neighbor lines. One that stands after code is alone."""
    run: list[tuple[int, str]] = []
    for number, text, alone in [*found, (0, "", True)]:
        note = TOOL_NOTE.match(text) is not None
        if run and (note or alone or number != run[-1][0] + 1):
            yield from _blocks(run, "comment")
            run = []
        if alone and not note:
            yield CodeText(number, "comment", text.strip())
        elif not note:
            run.append((number, text.removeprefix(" ")))


def python_texts(source: str, *, strings: bool) -> list[CodeText]:
    """Give each text of a Python file, in the order of the lines.

    Args:
        source: The whole file.
        strings: Read the error texts, the help texts and each other string too. A
            test uses strings as data, so they stay out there.
    """
    tree = ast.parse(source)
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    comments = [
        (one.start[0], one.string.lstrip("#:"), one.line[: one.start[1]].strip() != "")
        for one in tokens
        if one.type == tokenize.COMMENT
    ]
    found = [*_docstrings(tree), *_comments(comments)]
    if strings:
        found += _strings(tree)
    return sorted(found, key=lambda one: (one.line, one.kind))


def other_texts(source: str, *, page: bool) -> list[CodeText]:
    """Give each comment of a file in TOML, YAML or shell, or of a file of the page.

    Args:
        source: The whole file.
        page: The comments have the forms of JavaScript, CSS and HTML.
    """
    lines = []
    for comment in (SLASHES if page else HASH).finditer(source):
        text = next(part for part in comment.groups() if part is not None)
        before = source[: comment.start()]
        alone = before.rpartition("\n")[2].strip() != ""
        first = before.count("\n") + 1
        for number, line in enumerate(text.split("\n"), first):
            lines.append((number, line.strip().lstrip("*"), alone))
    return list(_comments(lines))


def file_texts(name: str, source: str) -> list[CodeText]:
    """Give each text of a file of code. The end of its name decides the form."""
    if name.endswith(".py"):
        return python_texts(source, strings=not name.startswith("tests/"))
    return other_texts(source, page=name.endswith(PAGE_ENDINGS))


def message_texts(message: str) -> list[CodeText]:
    """Give the title of a commit and each paragraph or item of its text."""
    return list(_blocks(list(enumerate(message.split("\n"), 1)), "message"))
