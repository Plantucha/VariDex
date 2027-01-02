# SPDX-License-Identifier: Apache-2.0
"""A very small program with its tests, for the mutation check."""

from pathlib import Path

from mutation import CONTROL, LIST

FILE, TEST = "src/varidex/judge.py", "tests/test_judge.py"
GOOD = (
    'LIMIT = 3\n\n\ndef is_good(a: int) -> bool:\n    """Say it."""\n'
    "    return a < LIMIT\n"
)
# The same program in other words. So each later commit changes one function.
BEFORE = GOOD.replace("a < LIMIT", "LIMIT > a")
# Nothing but the number 3 can show the difference between `<` and `<=`.
WEAK = (
    "from varidex import judge\n\n\ndef test_a() -> None:\n"
    "    assert judge.is_good(1)\n    assert not judge.is_good(9)\n"
)
STRONG = WEAK + "    assert not judge.is_good(3)\n    assert judge.is_good(2)\n"


def write(root: Path) -> None:
    """Write the program in its first form."""
    files = {
        "src/varidex/__init__.py": "",
        FILE: BEFORE,
        TEST: STRONG,
        CONTROL[0]: GOOD,
        CONTROL[1]: STRONG.replace("judge", "quality"),
        LIST: "",
        "tools/made_up.py": "",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
