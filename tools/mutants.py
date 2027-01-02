# SPDX-License-Identifier: Apache-2.0
"""Make each small change of a source file that a test must find.

A unit is a function, a method, or one statement outside of them. The SQL texts of the
reader stand in such statements, so they are units too. Each change stands in one place:
`<` becomes `<=`, a number grows by one, a call goes away. The rest of the file stays.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise

COMPARE = {
    ast.Lt: ("<", "<="),
    ast.LtE: ("<=", "<"),
    ast.Gt: (">", ">="),
    ast.GtE: (">=", ">"),
    ast.Eq: ("==", "!="),
    ast.NotEq: ("!=", "=="),
    ast.Is: ("is", "is not"),
    ast.IsNot: ("is not", "is"),
    ast.In: ("in", "not in"),
    ast.NotIn: ("not in", "in"),
}
ARITHMETIC = {
    ast.Add: ("+", "-"),
    ast.Sub: ("-", "+"),
    ast.Mult: ("*", "/"),
    ast.Div: ("/", "*"),
    ast.FloorDiv: ("//", "/"),
    ast.Mod: ("%", "*"),
    ast.Pow: ("**", "*"),
    ast.LShift: ("<<", ">>"),
    ast.RShift: (">>", "<<"),
    ast.BitOr: ("|", "&"),
    ast.BitAnd: ("&", "|"),
}
# A text with one of these words in capitals is SQL.
SQL = re.compile(r"\b(?:SELECT|FROM|WHERE|CASE|JOIN|CREATE|INSERT|AND|OR|IS NULL)\b")
# One piece of SQL. The first five forms have no change of their own.
SQL_PIECE = re.compile(
    r"""
    --[^\n]* | ::\s*\w+(?:\([\d,\s]*\))? | ->>? | \|\| | \bBETWEEN\b[^\n]*?\bAND\b
    | '(?P<text>(?:[^'\n]|'')*)'
    | (?P<word>\bIS\ NOT\ NULL\b | \bIS\ NULL\b | \bNOT\ EXISTS\b | \bNOT\ IN\b
        | \bAND\b | \bOR\b | \bLEFT\ JOIN\b | \bDISTINCT\b | \bNOT\b
        | \bmin\( | \bmax\()
    | (?P<sign><> | <= | >= | < | > | = | \+ | (?<=\s)-(?=\s))
    | (?P<number>(?<![\w.$])\d+(?![\w.]))
    """,
    re.VERBOSE,
)
SQL_NEW = {
    "IS NOT NULL": "IS NULL",
    "IS NULL": "IS NOT NULL",
    "NOT EXISTS": "EXISTS",
    "NOT IN": "IN",
    "AND": "OR",
    "OR": "AND",
    "LEFT JOIN": "JOIN",
    "DISTINCT": "",
    "NOT": "",
    "min(": "max(",
    "max(": "min(",
    "<>": "=",
    "<=": "<",
    ">=": ">",
    "<": "<=",
    ">": ">=",
    "=": "<>",
    "+": "-",
    "-": "+",
}
OPENING = re.compile(r"[rRbBfFuU]*(?:\"\"\"|'''|\"|')")
MARK = "XX"


@dataclass(frozen=True)
class Unit:
    """One part of a file with its first and last line."""

    name: str
    first: int
    last: int
    node: ast.stmt


@dataclass(frozen=True)
class Mutant:
    """One small change of one unit."""

    file: str
    unit: str
    line: int
    old: str
    new: str
    start: int
    end: int
    put: str

    @property
    def key(self) -> tuple[str, str, str, str]:
        """Name this change without a line number, which moves with each commit."""
        return self.file, self.unit, self.old, self.new

    def apply(self, source: str) -> str:
        """Return the source with this one change."""
        data = source.encode()
        return (data[: self.start] + self.put.encode() + data[self.end :]).decode()


def _names(statement: ast.stmt) -> str:
    """Name a statement outside of a function by what it sets."""
    targets: list[ast.expr] = []
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, ast.AnnAssign):
        targets = [statement.target]
    if len(targets) == 1 and isinstance(targets[0], ast.Tuple):
        targets = targets[0].elts
    return ", ".join(ast.unparse(target) for target in targets) or "<module>"


def units(tree: ast.Module) -> list[Unit]:
    """Return the units of a file. An import and a documentation text are none."""
    found = []
    waiting: list[tuple[str, ast.stmt]] = [("", node) for node in tree.body]
    while waiting:
        before, node = waiting.pop(0)
        last = node.end_lineno or node.lineno
        if isinstance(node, ast.ClassDef):
            waiting[:0] = [(f"{before}{node.name}.", part) for part in node.body]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            found.append(Unit(before + node.name, first, last, node))
        elif not isinstance(node, ast.Import | ast.ImportFrom) and not _is_text(node):
            found.append(Unit(before + _names(node), node.lineno, last, node))
    return found


def _is_text(node: ast.AST) -> bool:
    """Tell if a statement is only a text, such as a documentation text."""
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


class _Finder:
    """Find the places of a unit that can change."""

    def __init__(self, source: str) -> None:
        self.data = source.encode()
        self.starts = [0]
        for line in self.data.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))

    def start(self, node: ast.expr | ast.stmt) -> int:
        """Return the place of the first byte of a node."""
        return self.starts[node.lineno - 1] + node.col_offset

    def end(self, node: ast.expr | ast.stmt) -> int:
        """Return the place after the last byte of a node."""
        line = node.end_lineno or node.lineno
        return self.starts[line - 1] + (node.end_col_offset or 0)

    def sign(
        self, left: ast.expr, right: ast.expr, old: str, new: str
    ) -> tuple[int, int, str]:
        """Change the sign between two nodes."""
        first, last = self.end(left), self.start(right)
        between = self.data[first:last].decode()
        word = re.escape(old).replace(r"\ ", r"\s+")
        place = re.search(word, re.sub(r"#[^\n]*", _blank, between))
        if place is None:
            raise ValueError(f"no sign {old} between two nodes")
        return first + place.start(), first + place.end(), new

    def edits(self, node: ast.AST) -> Iterator[tuple[int, int, str]]:
        """Yield each change below a node."""
        yield from self._own(node)
        for child in _children(node):
            yield from self.edits(child)

    def _own(self, node: ast.AST) -> Iterator[tuple[int, int, str]]:
        """Yield the changes of one node alone."""
        if isinstance(node, ast.stmt):
            yield from self._statement(node)
        elif isinstance(node, ast.expr):
            yield from self._value(node)
        for test in _tests(node):
            if not isinstance(test, ast.Compare | ast.BoolOp | ast.Constant) and not (
                isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
            ):
                first, last = self.start(test), self.end(test)
                yield first, last, f"not ({self.data[first:last].decode()})"

    def _statement(self, node: ast.stmt) -> Iterator[tuple[int, int, str]]:
        """Yield the changes of a statement."""
        first, last = self.start(node), self.end(node)
        match node:
            case ast.Return(value=ast.expr() as value):
                if not isinstance(value, ast.Constant):
                    yield first + len("return"), last, " None"
            case ast.Expr() | ast.Raise():
                yield first, last, "pass"
            case ast.Break():
                yield first, last, "continue"
            case ast.Continue():
                yield first, last, "break"
            case ast.AugAssign(target=left, op=op, value=right):
                yield self.sign(left, right, *ARITHMETIC[type(op)])
            case _:
                pass

    def _value(self, node: ast.expr) -> Iterator[tuple[int, int, str]]:
        """Yield the changes of a value."""
        match node:
            case ast.Compare(left=left, ops=ops, comparators=others):
                sides = [left, *others]
                for before, op, after in zip(sides, ops, others, strict=False):
                    yield self.sign(before, after, *COMPARE[type(op)])
            case ast.BoolOp(op=op, values=values):
                signs = ("and", "or") if isinstance(op, ast.And) else ("or", "and")
                for before, after in pairwise(values):
                    yield self.sign(before, after, *signs)
            case ast.BinOp(left=left, op=op, right=right):
                yield self.sign(left, right, *ARITHMETIC[type(op)])
            case ast.UnaryOp(op=ast.Not()):
                yield self.start(node), self.start(node) + len("not"), ""
            case ast.Constant():
                yield from self._constant(node)
            case ast.JoinedStr(values=values):
                texts = [x for x in values if isinstance(x, ast.Constant)]
                if SQL.search(" ".join(str(text.value) for text in texts)):
                    for text in texts:
                        yield from self._sql(self.start(text), self.end(text))
            case _:
                pass

    def _constant(self, node: ast.Constant) -> Iterator[tuple[int, int, str]]:
        """Yield the changes of a number, a word, a truth value or a text in SQL."""
        first, last = self.start(node), self.end(node)
        value = node.value
        if isinstance(value, bool):
            yield first, last, str(not value)
        elif isinstance(value, int | float):
            yield first, last, repr(value + 1)
        elif isinstance(value, str):
            text = OPENING.sub("", self.data[first:last].decode(), count=1)
            inner = last - len(text.encode())
            if SQL.search(value):
                yield from self._sql(inner, last)
            elif value.strip() and not re.search(r"\s\S*\w", value):
                yield inner, inner, MARK

    def _sql(self, first: int, last: int) -> Iterator[tuple[int, int, str]]:
        """Yield the changes of one piece of SQL."""
        text = self.data[first:last].decode("latin-1")
        for piece in SQL_PIECE.finditer(text):
            kind = piece.lastgroup
            if kind is None:
                continue
            start, end = first + piece.start(kind), first + piece.end(kind)
            old = piece[kind]
            if kind == "text":
                yield start, start, MARK
            elif kind == "number":
                yield start, end, str(int(old) + 1)
            else:
                yield start, end, SQL_NEW[old]


def _blank(comment: re.Match[str]) -> str:
    """Put spaces in the place of a comment."""
    return " " * len(comment[0])


def _tests(node: ast.AST) -> list[ast.expr]:
    """Return the conditions of a node."""
    if isinstance(node, ast.If | ast.IfExp | ast.While):
        return [node.test]
    if isinstance(node, ast.comprehension):
        return node.ifs
    return []


def _children(node: ast.AST) -> Iterator[ast.AST]:
    """Yield the parts of a node that do work.

    A type and a decorator do none. The name and the class of a tag of the page are only
    its look.
    """
    match node:
        case ast.keyword(arg="cls"):
            return
        case ast.Call(func=ast.Name(id="tag"), args=[_, *rest], keywords=keywords):
            yield from [*rest, *keywords]
            return
        case _:
            pass
    for name, value in ast.iter_fields(node):
        if name in ("annotation", "returns", "decorator_list", "type_params"):
            continue
        if isinstance(node, ast.JoinedStr | ast.FormattedValue) and name != "value":
            parts = [x for x in getattr(node, "values", []) if _is_field(x)]
            yield from parts
            continue
        for part in value if isinstance(value, list) else [value]:
            if isinstance(part, ast.AST) and not _is_text(part):
                yield part


def _is_field(node: ast.AST) -> bool:
    """Tell if a part of a text with fields is a field."""
    return isinstance(node, ast.FormattedValue)


def mutants(file: str, source: str, chosen: list[Unit]) -> list[Mutant]:
    """Return each change of the chosen units of one file."""
    finder = _Finder(source)
    lines = source.split("\n")
    made: list[Mutant] = []
    times: Counter[tuple[str, str, str]] = Counter()
    for unit in chosen:
        for start, end, put in finder.edits(unit.node):
            line = finder.data[:start].count(b"\n")
            change = Mutant(file, unit.name, line + 1, "", "", start, end, put)
            after = change.apply(source).split("\n")[line]
            old, new = lines[line].strip(), after.strip()
            times[unit.name, old, new] += 1
            if (number := times[unit.name, old, new]) > 1:
                new += f" [{number}]"
            made.append(Mutant(file, unit.name, line + 1, old, new, start, end, put))
    return made


def read_units(source: str) -> list[Unit]:
    """Return the units of a source text."""
    return units(ast.parse(source))
