# SPDX-License-Identifier: Apache-2.0
"""The views of the page, its menu and its first answer."""

from collections.abc import Callable
from pathlib import Path

from varidex.page import about, changes, doctor, gaps, html, notice, one, risks, start
from varidex.page.book import Book
from varidex.page.html import Html, tag
from varidex.page.server import State, UnknownViewError
from varidex.page.texts import Texts

SHELL = Path(__file__).parent / "static" / "shell.html"
VIEWS: dict[str, Callable[[Book, State], Html]] = {
    "start": start.view,
    "serious": risks.serious,
    "carrier": risks.carrier,
    "all": changes.view,
    "doctor": doctor.view,
    "unread": gaps.view,
    "about": about.view,
    "notice": notice.view,
    "one": one.view,
}
# The page asks for a part of a view with this name. A part has no title and no menu.
PART = "part"
# These stand in no menu. A switch opens the notice, and a finding opens its change.
MENU = [name for name in VIEWS if name not in {"notice", "one"}]


def _counts(book: Book) -> dict[str, int]:
    """Count the findings of a view, one for each gene under Carrier status."""
    found = book.results.findings()
    carried = {one.row["gene_id"] for one in found if one.place != "serious"}
    serious = sum(one.place == "serious" for one in found)
    return {"serious": serious, "carrier": len(carried)}


def menu(on: str, book: Book) -> Html:
    """Make the menu. The view that is open has a mark."""
    texts, counts = book.texts, _counts(book)
    links = [
        tag(
            "button",
            texts(f"menu.{name}"),
            *([tag("i", str(counts[name]))] if name in counts else []),
            type="button",
            data_view=name,
            aria_current="page" if name == on else None,
        )
        for name in MENU
    ]
    later = tag("small", texts("menu.later"))
    return html.join([*links, tag("span", texts("menu.medicines"), later, cls="off")])


class Views:
    """Answers each question of the browser about one run."""

    def __init__(self, book: Book) -> None:
        """Keep the run and the texts."""
        self._book = book

    def __call__(self, state: State) -> dict[str, str]:
        """Give the parts of a view: its title, its menu and its body."""
        name, texts = state.get("view"), self._book.texts
        if name == PART:
            return {"main": gaps.part(self._book, state)}
        if not isinstance(name, str) or name not in VIEWS:
            raise UnknownViewError
        notice.choose(self._book, state)
        title = notice.title(self._book) if name == "notice" else texts(f"menu.{name}")
        return {
            "title": texts("shell.tab", view=title),
            "menu": menu(name, self._book),
            "main": VIEWS[name](self._book, state),
        }


def shell(run: str, texts: Texts) -> str:
    """Give the first page. It holds the name of the run and no result."""
    words = ("brand", "menu", "wait", "fault", "closed", "script", "foot")
    parts = {word: html.join([texts(f"shell.{word}")]) for word in words}
    named = html.join([texts("shell.run", run=run)])
    return SHELL.read_text(encoding="utf-8").format(
        run=named, first=next(iter(VIEWS)), **parts
    )
