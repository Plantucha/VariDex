# SPDX-License-Identifier: Apache-2.0
"""Each kind of small change is there, and nothing else of the file moves."""

import ast

import pytest

import mutants

CHANGES = {
    "x = a < b": ["x = a <= b"],
    "x = a <= b": ["x = a < b"],
    "x = a > b": ["x = a >= b"],
    "x = a >= b": ["x = a > b"],
    "x = a == b != c": ["x = a != b != c", "x = a == b == c"],
    "x = a is b": ["x = a is not b"],
    "x = a is not  b": ["x = a is  b"],
    "x = a in b": ["x = a not in b"],
    "x = a not in b": ["x = a in b"],
    "x = (a) < (b)": ["x = (a) <= (b)"],
    "x = a and b and c": ["x = a or b and c", "x = a and b or c"],
    "x = a or b": ["x = a and b"],
    "x = not a": ["x =  a"],
    "x = a + b - c": ["x = a + b + c", "x = a - b - c"],
    "x = a * b": ["x = a / b"],
    "x = a // b": ["x = a / b"],
    "x = a % b": ["x = a * b"],
    "x += a": ["x -= a"],
    "x = True": ["x = False"],
    "x = None": [],
    "x = ...": [],
    "x = 3": ["x = 4"],
    "x = 0.5": ["x = 1.5"],
    "x = 'word'": ["x = 'XXword'"],
    'x = r"\\d"': ['x = r"XX\\d"'],
    "x = 'a sentence'": [],
    "x = ' '": [],
    "x = b'a'": [],
    "x: int = 3": ["x: int = 4"],
    "x: 'int'": [],
    "x = a if b else c": ["x = a if not (b) else c"],
    "x = [a for a in b if c]": ["x = [a for a in b if not (c)]"],
    "x = f'{a:>3} {b + 1}'": ["x = f'{a:>3} {b - 1}'", "x = f'{a:>3} {b + 2}'"],
    "call(a)": ["pass"],
    "raise a": ["pass"],
    "x = tag('p', 'word', cls='wide')": ["x = tag('p', 'XXword', cls='wide')"],
    "import a": [],
    "'a sentence'": [],
    "x = 'é' < b": ["x = 'é' <= b", "x = 'XXé' < b"],
    "x = 'FROM a WHERE b <> 1'": [
        "x = 'FROM a WHERE b = 1'",
        "x = 'FROM a WHERE b <> 2'",
    ],
    "x = f'SELECT {a} AND b'": ["x = f'SELECT {a} OR b'"],
}
SQL = {
    "a BETWEEN 1 AND b": [],
    "a::DECIMAL(9, 4) -> b ->> c || d -- AND 1\n": [],
    "$1 a1 1.5": [],
    "a IS NOT NULL": ["a IS NULL"],
    "a IS NULL": ["a IS NOT NULL"],
    "NOT EXISTS a": ["EXISTS a"],
    "NOT IN a": ["IN a"],
    "NOT a": [" a"],
    "a OR b": ["a AND b"],
    "LEFT JOIN a": ["JOIN a"],
    "DISTINCT a": [" a"],
    "min(a) max(b)": ["max(a) max(b)", "min(a) min(b)"],
    "a < b <= c": ["a <= b <= c", "a < b < c"],
    "a > b >= c": ["a >= b >= c", "a > b > c"],
    "a = b": ["a <> b"],
    "a + b - c": ["a - b - c", "a + b + c"],
    "a 'one AND 1'": ["a 'XXone AND 1'"],
}


def _changed(text: str) -> list[str]:
    """Return the source after each of its changes."""
    found = mutants.mutants("a.py", text, mutants.read_units(text))
    return [one.apply(text) for one in found]


@pytest.mark.parametrize("text", list(CHANGES))
def test_change(text: str) -> None:
    """One line of Python has exactly these changes."""
    assert sorted(_changed(text)) == sorted(CHANGES[text])


@pytest.mark.parametrize("text", list(SQL))
def test_change_of_sql(text: str) -> None:
    """One piece of SQL has exactly these changes."""
    found = _changed(f'x = """SELECT\n{text}"""')
    wanted = [f'x = """SELECT\n{one}"""' for one in SQL[text]]
    assert sorted(found) == sorted(wanted)


def test_statements_of_a_function() -> None:
    """A loop, a return and a comment between two values."""
    text = (
        "@wraps(1)\n"
        "def f(a: 'int' = 1) -> 'int':\n"
        '    """Say 1."""\n'
        "    while a:\n"
        "        break\n"
        "    for b in a:\n"
        "        continue\n"
        "    if (a  # < no sign\n"
        "            < b):\n"
        "        return\n"
        "    return True\n"
        "    return (\n"
        "        a)\n"
    )
    wanted = [
        text.replace("= 1)", "= 2)"),
        text.replace("while a", "while not (a)"),
        text.replace("break", "continue"),
        text.replace("continue", "break"),
        text.replace("   < b", "   <= b"),
        text.replace("True", "False"),
        text.replace("return (\n        a)", "return None"),
    ]
    assert sorted(_changed(text)) == sorted(wanted)


def test_names_of_units() -> None:
    """A method has the name of its class, and a constant has its own name."""
    text = (
        '"""A text."""\nimport a\nA, B = 1, 2\nC: int = 3\nD = E = 4\n'
        "class F(G):\n    h: int = 5\n    @a\n    def i(self):\n        return self\n"
        "if A:\n    B = 2\nasync def j():\n    return a\n"
    )
    found = [(one.name, one.first, one.last) for one in mutants.read_units(text)]
    assert found == [
        ("A, B", 3, 3),
        ("C", 4, 4),
        ("D, E", 5, 5),
        ("F.h", 7, 7),
        ("F.i", 8, 10),
        ("<module>", 11, 12),
        ("j", 13, 14),
    ]


def test_same_change_two_times() -> None:
    """Two changes that look the same have two names."""
    text = "def f():\n    g()\n    g()\n"
    found = mutants.mutants("a.py", text, mutants.read_units(text))
    assert [one.key[2:] for one in found] == [("g()", "pass"), ("g()", "pass [2]")]
    assert [one.line for one in found] == [2, 3]


def test_sign_that_is_not_there() -> None:
    """The tool stops, and does not guess a place."""
    finder = mutants._Finder("a < b")
    compare = ast.parse("a < b", mode="eval").body
    assert isinstance(compare, ast.Compare)
    with pytest.raises(ValueError, match="no sign >"):
        finder.sign(compare.left, compare.comparators[0], ">", ">=")
