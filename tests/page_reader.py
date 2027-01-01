# SPDX-License-Identifier: Apache-2.0
"""Read a part of the page as a person sees it."""

from html.parser import HTMLParser


class Shown(HTMLParser):
    """Collect each text that a person sees."""

    def __init__(self, page: str) -> None:
        """Read the page."""
        super().__init__()
        self.parts: list[str] = []
        self.feed(page)

    def handle_data(self, data: str) -> None:
        """Keep one text."""
        self.parts.append(data)


def only(parts: list[str], words: str, number: int = 1) -> bool:
    """Tell if the words stand in exactly this number of texts."""
    return sum(words in part for part in parts) == number
