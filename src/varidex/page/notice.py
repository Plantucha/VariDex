# SPDX-License-Identifier: Apache-2.0
"""The results that stay hidden: the box that counts them, and the notice before them.

No text here names a gene, a disease or a change.
"""

from varidex.page import html
from varidex.page.book import Book
from varidex.page.html import Html, tag
from varidex.page.server import State

# The words that the browser sends to open the results or to hide them again.
CHOICES = {"show": True, "hide": False}


def choose(book: Book, state: State) -> None:
    """Open or hide the results when the person pressed one of the buttons."""
    choice = state.get("hidden")
    if isinstance(choice, str) and choice in CHOICES:
        book.results.open(on=CHOICES[choice])


def box(book: Book, view: str) -> Html:
    """Say how many results the pages hide, with a switch. It names none of them."""
    texts, found = book.texts, book.results.hidden()
    results, more = found["findings"], found["lines"] - found["findings"]
    if not results + more:
        return html.join([])
    on = book.results.opened
    lines: list[Html] = []
    if results:
        text = texts.number("hide.opened" if on else "hide.results", results)
        lines.append(tag("p", tag("b", text)))
    if more:
        name = "hide.opened_more" if on else "hide.more"
        lines.append(tag("p", texts.number(name, more)))
    lines.append(tag("p", texts.number("hide.why", results + more)))
    switch = tag(
        "button",
        tag("i"),
        tag("span", texts("hide.switch")),
        " ",
        tag("em", texts("hide.on" if on else "hide.off")),
        type="button",
        cls="sw",
        aria_pressed=str(on).lower(),
        data_view=view if on else "notice",
        data_hidden="hide" if on else None,
        data_back=None if on else view,
    )
    return tag("div", tag("div", *lines), switch, cls="hide")


def absent(book: Book, name: str) -> str:
    """Say that a list is empty. With a hidden result the sentence leaves it out."""
    found, closed = book.results.hidden()["findings"], not book.results.opened
    return book.texts(f"{name}_hidden" if found and closed else name)


def title(book: Book) -> str:
    """Name the notice. It does not name a gene."""
    return book.texts.number("notice.title", book.results.hidden()["lines"])


def view(book: Book, state: State) -> Html:
    """Say what a hidden result can tell, and let the person choose."""
    texts, number = book.texts, book.results.hidden()["lines"]
    back = state.get("back")
    parts = []
    for name in ("can", "cannot", "before"):
        parts += [
            tag("h2", texts(f"notice.{name}_head"), cls="low"),
            tag("p", texts(f"notice.{name}")),
        ]
    buttons = [
        tag(
            "button",
            texts.number(f"notice.{choice}", number),
            type="button",
            cls="btn",
            data_view=back if isinstance(back, str) else "start",
            data_hidden=choice,
        )
        for choice in CHOICES
    ]
    until = tag("b", texts("notice.until")), " ", texts("notice.rule")
    return html.join(
        [
            tag("h1", title(book), tabindex="-1"),
            tag("p", texts.number("hide.why", number), cls="lead"),
            tag("p", texts.number("notice.question", number), cls="lead"),
            tag("div", *parts, tag("div", *buttons, cls="acts"), cls="card"),
            tag("p", *until, cls="note"),
        ]
    )
