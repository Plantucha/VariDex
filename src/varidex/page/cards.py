# SPDX-License-Identifier: Apache-2.0
"""The parts that more than one view has: the head, the card of a finding, the notes."""

from collections.abc import Iterable

from varidex.page import html
from varidex.page.book import Book
from varidex.page.html import Html, tag
from varidex.page.results import Finding, Row
from varidex.page.texts import Texts
from varidex.rules.disease import Link

SHOWN = 2  # the number of diseases that a card names


def head(name: str, texts: Texts) -> Html:
    """Make the head of a view and its first sentence."""
    title = tag("h1", texts(f"{name}.title"), tabindex="-1")
    return html.join([title, tag("p", texts(f"{name}.lead"), cls="lead")])


def clinvar_word(row: Row, texts: Texts) -> str:
    """Give the class at ClinVar in its own words."""
    if row["clinvar"] is None:
        return texts("class.no_record")
    if row["side"] == "disagree":
        return texts("class.disagree")
    return str(row["clinvar"]).replace("_", " ").replace("|", ", ")


def our_word(row: Row, texts: Texts) -> str:
    """Give the class of our rules."""
    return texts(f"class.{row['class']}")


def our_note(book: Book, row: Row) -> str:
    """Give the points of our class, or the reason why there is no class."""
    if row["class"] == "no_class":
        return book.texts(f"card.no_class.{row['reason']}")
    name = "card.point_note" if row["points"] == 1 else "card.ours_note"
    return book.texts(name, points=points(row["points"]), rules=book.run.rules)


def points(number: int) -> str:
    """Write points with a real minus."""
    return f"{number:,}".replace("-", "\N{MINUS SIGN}")


def badges(row: Row, texts: Texts, *before: str) -> Html:
    """Show the two badges of a change, behind other parts."""
    both = html.evidence(row["evidence"], texts), html.file(row["file"], texts)
    return tag("div", *before, *both, cls="badges")


def differs(row: Row, texts: Texts) -> Html:
    """Say that the two classes stand on other sides, or say nothing."""
    if not row["differs"]:
        return html.join([])
    return tag("span", texts("card.differs"), cls="diff")


def diseases(one: Finding, texts: Texts) -> str:
    """Name the first two diseases of the gene and count the others."""
    return named(one.gene.links, texts)


def named(links: Iterable[Link], texts: Texts) -> str:
    """Name the first two diseases of these links and count the others."""
    names = list(dict.fromkeys(link.name for link in links))
    if not names:
        return texts("card.no_disease")
    shown = ", ".join(names[:SHOWN])
    if len(names) <= SHOWN:
        return shown
    return texts("card.more_diseases", names=shown, more=len(names) - SHOWN)


def name(row: Row) -> str:
    """Name a change as a laboratory does, without its transcript."""
    return str(row["hgvsc"] or row["change"]).split(":")[-1]


def effect(row: Row, texts: Texts) -> list[str]:
    """Give the short name of the effect and its sentence."""
    return texts.row(f"effect.{row['effect'] or 'sequence_variant'}")


def meaning(one: Finding, texts: Texts) -> str:
    """Say what the copies mean for the disease, or nothing when one copy is enough."""
    modes = one.gene.modes
    if "unknown" in modes:
        return texts("card.meaning.not_known")
    held = "both" if one.copies == "each" else one.copies
    way = next(iter(modes)) if len(modes) == 1 else "mixed"
    if way == "mixed" and "recessive" not in modes:
        return ""
    name = f"card.meaning.{held}_{way}"
    return texts(name) if texts.has(name) else ""


def _says(title: str, word: str, note: str) -> Html:
    return tag(
        "div",
        tag("span", title),
        tag("strong", word),
        tag("div", note, cls="small soft"),
    )


def clinvar_note(book: Book, row: Row) -> str:
    """Give the stars and the day of ClinVar."""
    if row["clinvar"] is None:
        return book.texts("card.no_clinvar_note", day=book.clinvar_day)
    return book.texts("card.clinvar_note", stars=row["stars"], day=book.clinvar_day)


def why(row: Row, back: str, texts: Texts) -> Html:
    """Link a finding with the page of its change. That page leads back to the view."""
    return html.go(texts("card.why"), "one", id=row["id"], back=back)


def finding(book: Book, one: Finding, back: str) -> Html:
    """Make the card of one finding for the view `back`."""
    texts, row = book.texts, one.row
    sentences = [
        texts(f"card.copies.{one.copies}"),
        effect(row, texts)[1],
        meaning(one, texts),
        texts("card.not_harmless") if row["class"] == "uncertain" else "",
        texts("card.poor") if row["file"] == "poor" else "",
    ]
    title = [
        tag("b", row["gene"] or texts("card.no_gene")),
        tag("span", diseases(one, texts)),
        tag("code", name(row), cls="small"),
        differs(row, texts),
    ]
    if one.gene.notice.related:
        title.append(tag("span", texts("card.related"), cls="small soft"))
    return tag(
        "article",
        tag("header", *title),
        tag(
            "div",
            _says(
                texts("card.clinvar"),
                clinvar_word(row, texts),
                clinvar_note(book, row),
            ),
            _says(texts("card.ours"), our_word(row, texts), our_note(book, row)),
            badges(row, texts),
            cls="says",
        ),
        tag(
            "p",
            " ".join(filter(None, sentences)),
            " ",
            why(row, back, texts),
            cls="small after",
        ),
        cls="find",
    )


def limit(book: Book) -> Html:
    """Say what the word `uncertain` means, and count the entries with few stars."""
    texts, few = book.texts, book.results.counts()["few_stars"]
    parts = [tag("p", tag("b", texts("limit.head")), " ", texts("limit.text"))]
    if few:
        parts.append(tag("p", texts.number("limit.few_stars", few)))
    return tag("div", *parts, cls="note")
