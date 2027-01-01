# SPDX-License-Identifier: Apache-2.0
"""Each text that the page shows. They stand in `TEXT_FILES` and nowhere else."""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import cast

FOLDER = Path(__file__).parent
# The second file holds the texts of the page "One change", with each answer of a rule.
# The third one holds the texts of the page "For the doctor".
# The fourth one holds the texts about the regions that the file did not read well.
TEXT_FILES = tuple(
    FOLDER / name
    for name in (
        "texts.toml",
        "change-texts.toml",
        "doctor-texts.toml",
        "gap-texts.toml",
    )
)


class Texts:
    """The texts by name, as `about.title`. An absent name is an error, never empty."""

    def __init__(self, texts: Mapping[str, object]) -> None:
        """Keep the tables of the file."""
        self._texts = texts

    def _find(self, name: str) -> object:
        found: object = self._texts
        for key in name.split("."):
            if not isinstance(found, Mapping):
                raise KeyError(name)
            found = found[key]
        return found

    def __call__(self, name: str, /, **values: object) -> str:
        """Give one text and put the values in its places."""
        found = self._find(name)
        if not isinstance(found, str):
            raise KeyError(name)
        return found.format_map(values)

    def number(self, name: str, count: int, **values: object) -> str:
        """Give the text for one thing, or the text for another number of them."""
        word = "one" if count == 1 else "many"
        return self(f"{name}.{word}", count=f"{count:,}", **values)

    def names(self, name: str) -> list[str]:
        """Name the texts of one table, in the order of the file."""
        found = self._find(name)
        if not isinstance(found, dict):
            raise KeyError(name)
        return list(found)

    def has(self, name: str) -> bool:
        """Tell if a text or a table of this name exists."""
        try:
            self._find(name)
        except KeyError:
            return False
        return True

    def row(self, name: str) -> list[str]:
        """Give the texts of one row."""
        found = self._find(name)
        if not isinstance(found, list):
            raise KeyError(name)
        return cast(list[str], found)

    def rows(self, name: str) -> list[list[str]]:
        """Give the rows of a fixed table."""
        return cast(list[list[str]], self.row(name))


def load(*paths: Path) -> Texts:
    """Read the files of the texts.

    Raises:
        ValueError: Two files have a table of the same name.
    """
    found: dict[str, object] = {}
    for path in paths or TEXT_FILES:
        tables = tomllib.loads(path.read_text(encoding="utf-8"))
        if both := sorted(tables.keys() & found.keys()):
            raise ValueError(path.name, both)
        found |= tables
    return Texts(found)
