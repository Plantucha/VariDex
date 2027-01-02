# SPDX-License-Identifier: Apache-2.0
"""The views of the findings: Serious inherited risks and Carrier status."""

from collections.abc import Iterable
from itertools import groupby

from varidex.page import cards, gaps, html, notice
from varidex.page.book import Book
from varidex.page.html import Html, tag
from varidex.page.results import Finding, first_list
from varidex.page.server import State
from varidex.page.texts import Texts


def _part(book: Book, title: str, found: Iterable[Finding]) -> list[Html]:
    """Show the findings below a title. With no finding there is no title."""
    shown = [cards.finding(book, one, "serious") for one in found]
    return [tag("h2", title), *shown] if shown else []


def serious(book: Book, _state: State) -> Html:
    """Show each harmful change that can matter for the person."""
    texts = book.texts
    found = [one for one in book.results.findings() if one.place == "serious"]
    parts = [cards.head("serious", texts), notice.box(book, "serious")]
    if not found:
        uncertain = f"{book.results.counts()['uncertain']:,}"
        empty = tag(
            "div",
            tag("h2", notice.absent(book, "serious.empty")),
            tag("p", texts("serious.empty_uncertain", count=uncertain)),
            cls="card empty",
        )
        absent = tag("b", texts("serious.absent")), " ", texts("serious.absent_more")
        unread = gaps.later("first", book)
        return html.join([*parts, empty, tag("p", *absent, cls="note"), unread])
    listed = first_list()
    about = texts(
        "serious.first_note",
        name=listed["name"],
        version=listed["version"],
        count=len(listed["genes"]),
    )
    first = [cards.finding(book, one, "serious") for one in found if one.first]
    proven = [one for one in found if one.gene.links and not one.first]
    unproven = [one for one in found if not one.gene.links and not one.first]
    parts += [
        tag("h2", texts("serious.first")),
        tag("p", about, cls="soft"),
        *(first or [tag("p", notice.absent(book, "serious.first_none"))]),
        gaps.later("first", book),
        *_part(book, texts("serious.other"), proven),
        *_part(book, texts("serious.unproven"), unproven),
        cards.limit(book),
    ]
    return html.join(parts)


def _cells(one: Finding, texts: Texts) -> list[Html]:
    """Make the three cells that both tables of carriers have."""
    row = one.row
    stars = (
        [tag("div", texts("carrier.stars", stars=row["stars"]), cls="small soft")]
        if row["clinvar"]
        else []
    )
    return [
        tag("div", cards.clinvar_word(row, texts), *stars),
        tag("div", cards.our_word(row, texts), " ", cards.differs(row, texts)),
        cards.badges(row, texts),
    ]


def _pair(book: Book, pair: list[Finding]) -> Html:
    """Show two or more harmful changes in one gene, each on one copy."""
    texts = book.texts
    rows = [
        [
            tag(
                "div",
                tag("code", cards.name(one.row)),
                tag("div", cards.effect(one.row, texts)[0], cls="small soft"),
                tag("div", cards.why(one.row, "carrier", texts)),
            ),
            *_cells(one, texts),
        ]
        for one in pair
    ]
    return tag(
        "article",
        tag(
            "header",
            tag("b", pair[0].row["gene"]),
            tag("span", cards.diseases(pair[0], texts)),
        ),
        tag("p", tag("b", texts("carrier.pair_head")), " ", texts("carrier.pair_text")),
        html.table([texts("carrier.change"), *_heads(texts)], rows, "stack"),
        cls="find",
    )


def _heads(texts: Texts) -> list[str]:
    return [texts("card.clinvar"), texts("card.ours"), texts("carrier.badges")]


def pairs(found: Iterable[Finding]) -> list[list[Finding]]:
    """Put the changes of each gene with two or more harmful ones together."""
    chosen = sorted(
        (one for one in found if one.place == "pair"),
        key=lambda one: (one.row["gene"], one.row["id"]),
    )
    return [list(x) for _, x in groupby(chosen, lambda one: str(one.row["gene"]))]


def carrier(book: Book, _state: State) -> Html:
    """Show each gene with one harmful copy, and the ones where nobody can tell."""
    texts = book.texts
    found = book.results.findings()
    parts = [cards.head("carrier", texts), notice.box(book, "carrier")]
    both = pairs(found)
    if both:
        parts += [tag("h2", texts("carrier.pairs")), *(_pair(book, x) for x in both)]
    rows = [
        [
            tag(
                "div",
                tag("b", one.row["gene"]),
                tag("div", cards.diseases(one, texts), cls="small soft"),
                tag("div", tag("code", cards.name(one.row)), cls="small"),
                tag("div", cards.why(one.row, "carrier", texts)),
            ),
            *_cells(one, texts),
        ]
        for one in sorted(found, key=lambda one: (one.row["gene"] or "", one.row["id"]))
        if one.place == "carrier"
    ]
    parts.append(tag("h2", texts("carrier.one")))
    if rows:
        heads = [texts("carrier.gene"), *_heads(texts)]
        parts.append(html.table(heads, rows, "stack"))
    else:
        parts.append(tag("p", notice.absent(book, "carrier.none")))
    return html.join([*parts, tag("p", texts("carrier.note"), cls="note")])
