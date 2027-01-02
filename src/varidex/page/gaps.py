# SPDX-License-Identifier: Apache-2.0
"""The view Not checked, and the lines about it on the other views.

Each of them is a part that the page asks for later, because the count takes longer than
the first page may take.
"""

from collections.abc import Callable, Iterable

from varidex.page import cards, html
from varidex.page.book import Book
from varidex.page.html import Html, go, tag
from varidex.page.results import first_list
from varidex.page.server import State, UnknownViewError
from varidex.page.texts import Texts
from varidex.page.unread import Count, Gap, Part

VIEW = "unread"
# So many genes stand in the table, and so many names in the line on another view.
MOST, FEW = 20, 5
# A browser that asks for a part gets an answer after this time at the latest.
SECONDS = 1.0
SMALL = 0.001
RING = {"cx": 18, "cy": 18, "r": 15.9155, "fill": "none", "stroke_width": 4}


def share(part: Part, texts: Texts) -> str:
    """Write a share. A small one never becomes 0, and a large one never 100."""
    if 0 < part.share < SMALL:
        return texts("unread.small")
    if 1 - SMALL < part.share < 1:
        return texts("unread.large")
    return texts("unread.share", share=f"{part.share * 100:.1f}".removesuffix(".0"))


def later(name: str, book: Book) -> Html:
    """Hold the place of a part, with a ring that shows how far the count is."""
    count, texts = book.unread, book.texts
    done = round(100 * count.done / count.total)
    ring = tag(
        "svg",
        tag("circle", stroke="var(--line)", **RING),
        tag("circle", stroke="var(--key)", stroke_dasharray=f"{done} 100", **RING),
        viewBox="0 0 36 36",
        aria_hidden="true",
    )
    return tag(
        "div",
        ring,
        tag("span", texts("unread.waits")),
        cls="part",
        role="progressbar",
        aria_label=texts("unread.waits"),
        aria_valuemin=0,
        aria_valuemax=100,
        aria_valuenow=done,
        data_later=name,
    )


def _open(genes: Iterable[Gap], book: Book) -> list[Gap]:
    """Leave out each gene with a hidden result, and each gene with no gap."""
    closed = book.results.closed_genes()
    return [one for one in genes if one.unread and one.gene_id not in closed]


def _closed_note(book: Book) -> list[Html]:
    """Tell of the rule while the page hides a result, also when it left out no gene."""
    if book.results.opened or not book.results.hidden()["lines"]:
        return []
    return [tag("p", book.texts("unread.genes.hidden"), cls="small soft")]


def _bar(part: Part) -> Html:
    return tag(
        "svg",
        tag("rect", width=f"{part.share * 100:.2f}", height=10, fill="var(--bar)"),
        viewBox="0 0 100 10",
        preserveAspectRatio="none",
        aria_hidden="true",
    )


def _chromosomes(count: Count, texts: Texts) -> Iterable[Html]:
    """Show the share of each chromosome, as a bar and as a number."""
    words = ("chromosome", "share")
    heads = [texts(f"unread.chromosomes.{word}") for word in words]
    lines = [
        tag(
            "tr",
            tag("th", one.name.removeprefix("chr"), scope="row"),
            tag("td", _bar(one)),
            tag("td", share(one, texts), cls="n"),
        )
        for one in count.chromosomes
    ]
    head = tag(
        "tr",
        tag("th", heads[0], scope="col"),
        tag("th", heads[1], scope="col", colspan=2),
    )
    notes = [texts("unread.chromosomes.about"), texts("unread.chromosomes.apart")]
    if count.whole:
        whole = texts("unread.chromosomes.whole", share=share(count.whole, texts))
        notes.insert(0, whole)
    if count.absent:
        names = ", ".join(name.removeprefix("chr") for name in count.absent)
        notes.append(texts("unread.chromosomes.absent", names=names))
    yield tag("h2", texts("unread.chromosomes.head"))
    yield tag(
        "div",
        tag("table", head, *lines, cls="bars"),
        tag("p", " ".join(notes), cls="small soft after"),
        cls="card",
    )


def _genes(count: Count, book: Book) -> Iterable[Html]:
    """Show the genes with a proven disease that have the largest gaps."""
    texts = book.texts
    found = [one for one in _open(count.genes, book) if one.links]
    yield tag("h2", texts("unread.genes.head"))
    if not found:
        note = _closed_note(book)
        name = "none_hidden" if note else "none"
        yield tag("p", texts(f"unread.genes.{name}"))
        yield from note
        return
    about = texts("unread.genes.about", count=f"{len(found):,}", most=MOST)
    yield tag("p", about, cls="small soft")
    yield from _closed_note(book)
    rows = [
        [
            tag("b", one.name),
            cards.named(one.links, texts),
            share(one, texts),
            texts(f"unread.reason.{one.reason or 'none'}"),
        ]
        for one in found[:MOST]
    ]
    words = ("gene", "disease", "share", "reason")
    yield html.table([texts(f"unread.genes.{x}") for x in words], rows, "stack")


def _page(count: Count, book: Book) -> Html:
    if not count.known:
        return tag("p", book.texts("unread.unknown"), cls="note")
    return html.join([*_chromosomes(count, book.texts), *_genes(count, book)])


def _whole(count: Count, name: str, texts: Texts) -> str:
    """Tell the share of all chromosomes without Y, or why no share is there."""
    if not count.known:
        return texts("unread.unknown")
    if not count.whole:
        return texts("unread.only_y")
    return texts(f"unread.line.{name}", share=share(count.whole, texts))


def _start(count: Count, book: Book) -> Html:
    texts = book.texts
    line = _whole(count, "start", texts)
    return tag("p", line, " ", go(texts("unread.line.open"), VIEW), cls="note")


def _first(count: Count, book: Book) -> Html:
    """Name the genes with a gap among the ones that laboratories report first."""
    texts = book.texts
    if not count.known:
        return tag("p", texts("unread.unknown"), cls="note")
    listed = set(first_list()["genes"])
    counted = [one for one in count.genes if one.name in listed]
    # With a hidden gene in this number, a reader can find it by a subtraction.
    gaps = _open(counted, book)
    lines = []
    if counted:
        lines.append(texts("unread.line.first", counted=len(counted), count=len(gaps)))
    if absent := len(listed) - len(counted):
        lines.append(
            texts("unread.line.first_absent", count=absent, listed=len(listed))
        )
    if largest := gaps[:FEW]:
        names = [
            texts("unread.line.gene", gene=one.name, share=share(one, texts))
            for one in largest
        ]
        lines.append(texts("unread.line.largest", names=", ".join(names)))
    link = go(texts("unread.line.open"), VIEW)
    return tag("div", tag("p", " ".join(lines), " ", link), *_closed_note(book))


def _doctor(count: Count, book: Book) -> Html:
    return tag("p", _whole(count, "doctor", book.texts))


PARTS: dict[str, Callable[[Count, Book], Html]] = {
    "unread": _page,
    "start": _start,
    "first": _first,
    "doctor": _doctor,
}


def part(book: Book, state: State) -> Html:
    """Give one part, or its ring again when the count still runs."""
    name = state.get("part")
    if not isinstance(name, str) or name not in PARTS:
        raise UnknownViewError
    count = book.unread.wait(SECONDS)
    if count:
        return PARTS[name](count, book)
    if book.unread.failed:
        return tag("p", book.texts("unread.failed"), cls="note")
    return later(name, book)


def view(book: Book, _state: State) -> Html:
    """Show what the file did not read, and what nobody looked at."""
    texts = book.texts
    heads = [texts(f"unread.kinds.{word}") for word in ("what", "why")]
    return html.join(
        [
            cards.head(VIEW, texts),
            later("unread", book),
            tag("h2", texts("unread.kinds.head")),
            html.table(heads, texts.rows("unread.kinds.rows"), "stack"),
        ]
    )
