# SPDX-License-Identifier: Apache-2.0
"""Look for each quote of the rules file on its page of the guideline.

The text of the guideline is not ours, so it is not in the repository. This tool gets
its place as an argument: a text file where the number of each page stands at its foot.
"""

import argparse
import re
import sys
from pathlib import Path

from varidex.rules import rulebook

FOOT = re.compile(r"^Copyright © ACGS 2024 Page (\d+)\s*$", re.MULTILINE)


def pages(text: str) -> dict[int, str]:
    """Cut the text into its pages, with one space between two words."""
    found: dict[int, str] = {}
    start = 0
    for foot in FOOT.finditer(text):
        found[int(foot[1])] = " ".join(text[start : foot.start()].split())
        start = foot.end()
    return found


def absent(book: rulebook.Rulebook, found: dict[int, str]) -> list[str]:
    """Give each quote that is not on its page, with the pages that have it."""
    wrong = []
    for origin in book.origins:
        if origin.page is None or origin.quote in found.get(origin.page, ""):
            continue
        other = [page for page, text in found.items() if origin.quote in text]
        wrong.append(f"page {origin.page}, found on {other}: {origin.quote}")
    return wrong


def main(argv: list[str] | None = None) -> int:
    """Run the check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("guideline", type=Path)
    args = parser.parse_args(argv)
    book = rulebook.load()
    found = pages(args.guideline.read_text(encoding="utf-8"))
    wrong = absent(book, found)
    quotes = sum(origin.page is not None for origin in book.origins)
    for line in wrong:
        print(f"RED {line}")
    print(f"{quotes} quotes, {len(wrong)} not on their page, {len(found)} pages")
    print(f"{sum(bool(o.source) for o in book.origins)} come from another source")
    print(f"{sum(bool(o.choice) for o in book.origins)} are our own choice")
    return 1 if wrong or not found else 0


if __name__ == "__main__":
    sys.exit(main())
