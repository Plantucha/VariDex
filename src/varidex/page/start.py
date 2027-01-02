# SPDX-License-Identifier: Apache-2.0
"""The view Start: what to look at first, what the file holds, what it cannot tell."""

from varidex.page import cards, gaps, html, notice, risks
from varidex.page.book import Book
from varidex.page.html import Html, go, tag
from varidex.page.results import Finding
from varidex.page.server import State

# The page Serious inherited risks shows all. More cards than these tell a person less.
FIRST_CARDS = 5


def _pair(book: Book, pair: list[Finding]) -> Html:
    """Give two harmful changes in one gene a line of their own."""
    texts = book.texts
    return tag(
        "article",
        tag(
            "header",
            tag("b", pair[0].row["gene"]),
            tag("span", cards.diseases(pair[0], texts)),
            tag("span", texts("start.pair"), cls="diff"),
        ),
        tag("p", texts("carrier.pair_head"), " ", texts("carrier.pair_text")),
        *(
            cards.badges(one.row, texts, tag("code", cards.name(one.row)))
            for one in pair
        ),
        tag("p", go(texts("start.pair_open"), "carrier"), cls="after"),
        cls="find pair",
    )


def _facts(book: Book) -> Html:
    """Count what the run read, judged and could not decide."""
    counts = book.results.counts()
    numbers = {"read": book.results.read(), **counts}
    shown = (
        tag(
            "div",
            tag("b", f"{numbers[name]:,}"),
            tag("span", book.texts(f"start.facts.{name}")),
        )
        for name in ("read", "judged", "uncertain")
    )
    return tag("div", *shown, cls="facts")


def view(book: Book, _state: State) -> Html:
    """Show the findings to look at first, near the top how many stay hidden."""
    texts, found = book.texts, book.results.findings()
    serious = [one for one in found if one.place == "serious"]
    pairs = risks.pairs(found)
    number = len(serious) + len(pairs)
    carried = len({one.row["gene_id"] for one in found if one.place == "carrier"})
    title = notice.absent(book, "start.none")
    if number:
        title = texts.number("start.head", number)
    parts = [
        tag("h1", title, tabindex="-1"),
        tag("p", texts("start.lead"), cls="lead"),
        notice.box(book, "start"),
        _facts(book),
    ]
    if number:
        parts += [
            tag("h2", texts("start.first")),
            tag("p", texts("start.pathogenic"), cls="soft"),
            *(_pair(book, pair) for pair in pairs),
            *(cards.finding(book, one, "start") for one in serious[:FIRST_CARDS]),
        ]
    else:
        absent = texts("serious.absent"), texts("serious.absent_more")
        parts.append(tag("p", tag("b", absent[0]), " ", absent[1], cls="note"))
    if len(serious) > FIRST_CARDS:
        parts.append(tag("p", go(texts("start.all", count=len(serious)), "serious")))
    carrier = (
        texts.number("start.carrier", carried)
        if carried
        else notice.absent(book, "start.no_carrier")
    )
    uncertain = f"{book.results.counts()['uncertain']:,}"
    parts += [
        tag("h2", texts("start.also")),
        tag(
            "div",
            tag(
                "div",
                tag("h3", texts("carrier.title")),
                tag("p", carrier),
                go(texts("start.open_carrier"), "carrier"),
                cls="card",
            ),
            tag(
                "div",
                tag("h3", texts("start.unsure")),
                tag("p", texts("start.uncertain", count=uncertain)),
                go(texts("start.open_all"), "all"),
                cls="card",
            ),
            cls="two",
        ),
        cards.limit(book),
        gaps.later("start", book),
        tag("h2", texts("start.cannot")),
        tag("ul", *(tag("li", line) for line in texts.row("start.cannot_list"))),
    ]
    return html.join(parts)
