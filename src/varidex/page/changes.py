# SPDX-License-Identifier: Apache-2.0
"""The view All changes: the filters, the table in parts of 100 lines, and its file."""

from collections.abc import Iterable, Iterator

from varidex.page import cards, html, saved
from varidex.page import changes_sql as sql
from varidex.page.book import Book
from varidex.page.filters import CHOICES, GENE_LENGTH, ON, SWITCHES, Filters, effects
from varidex.page.html import Html, go, tag
from varidex.page.results import Row
from varidex.page.server import State

LINES = 100
VIEW = "all"


def _select(name: str, options: Iterable[tuple[str, str]], on: str | None) -> Html:
    """Make a list to pick one word from. The first line stands for each word."""
    return tag(
        "select",
        *(
            tag("option", text, value=value, selected="" if value == on else None)
            for value, text in options
        ),
        name=name,
    )


def _form(book: Book, filters: Filters) -> Html:
    """Show the filters with what the person picked."""
    texts, picked = book.texts, filters.picked
    words = {
        "effect": {code: texts.row(f"effect.{code}")[0] for code in effects(texts)},
        "class": {name: texts(f"class.{name}") for name in CHOICES["class"]},
        "evidence": {name: texts(f"badge.{name}") for name in CHOICES["evidence"]},
        "file": {name: texts(f"badge.{name}") for name in CHOICES["file"]},
    }
    gene = tag(
        "input",
        name="gene",
        value=picked.get("gene", ""),
        maxlength=GENE_LENGTH,
        autocomplete="off",
        spellcheck="false",
        placeholder=texts("all.any.gene"),
    )
    fields = [tag("label", texts("all.gene"), gene)]
    for name, offered in words.items():
        options = [("", texts(f"all.any.{name}")), *offered.items()]
        made = _select(name, options, picked.get(name))
        fields.append(tag("label", texts(f"all.{name}"), made))
    switches = [
        tag(
            "label",
            tag(
                "input",
                type="checkbox",
                name=name,
                value=ON,
                checked="" if name in picked else None,
            ),
            tag("span", texts(f"all.switch.{name}")),
            cls="check",
        )
        for name in SWITCHES
    ]
    return tag(
        "form",
        tag("div", *fields, cls="filters"),
        tag("p", texts("all.star"), cls="small soft"),
        tag("div", *switches, cls="filters"),
        tag("div", tag("button", texts("all.apply"), type="submit", cls="btn")),
        data_ask=VIEW,
    )


def _hidden(book: Book) -> Html:
    """Say with each filter that some changes stand in no line. It names no gene."""
    texts, number = book.texts, book.results.hidden()["lines"]
    if not number:
        return html.join([])
    if book.results.opened:
        text = texts.number("all.opened", number)
        link = go(texts("all.hide"), VIEW, hidden="hide")
    else:
        text = (
            f"{texts.number('all.hidden', number)} {texts.number('hide.why', number)}"
        )
        link = go(texts("all.notice"), "notice", back=VIEW)
    return tag("p", text, " ", link, cls="note")


def _lines(book: Book, filters: Filters, rows: list[Row]) -> Html:
    """Show one line for each change in a gene."""
    texts = book.texts
    names = ("change", "gene", "effect", "clinvar", "ours", "badges")
    lines = [
        [
            go(row["change"], "one", id=row["id"], back=VIEW, **filters.picked),
            row["gene"] or texts("card.no_gene"),
            cards.effect(row, texts)[0],
            cards.clinvar_word(row, texts),
            tag("div", cards.our_word(row, texts), " ", cards.differs(row, texts)),
            cards.badges(row, texts),
        ]
        for row in rows
    ]
    return html.table([texts(f"all.head.{name}") for name in names], lines, "stack")


def _genes(book: Book, filters: Filters, rows: list[Row]) -> Html:
    """Show one line for each gene. Its name opens the changes of this gene."""
    texts = book.texts
    names = ("gene", "lines", "clinvar_harmful", "ours_harmful", "differs")
    lines = [
        [
            (
                go(row["gene"], VIEW, **filters.without("genes", gene=row["gene"]))
                if row["gene"]
                else texts("card.no_gene")
            ),
            *(f"{row[name]:,}" for name in ("lines", "clinvar", "ours", "differs")),
        ]
        for row in rows
    ]
    return html.table([texts(f"all.head.{name}") for name in names], lines, "stack")


def _part(state: State, number: int) -> int:
    """Give the part of the table that the browser asks for, and no part behind it."""
    asked = state.get("part")
    last = max(number - 1, 0) // LINES
    if not isinstance(asked, str) or not (asked.isascii() and asked.isdigit()):
        return 0
    return min(int(asked[:9]), last)


def _pager(book: Book, filters: Filters, part: int, number: int) -> Iterator[Html]:
    """Make the buttons under the table."""
    texts, picked = book.texts, filters.picked
    steps = [("before", part - 1, part > 0)]
    steps.append(("next", part + 1, (part + 1) * LINES < number))
    for name, to, there in steps:
        if there:
            button = texts(f"all.{name}", count=LINES)
            yield _button(button, picked | {"part": str(to)})
    yield _button(texts("all.save"), picked | {"part": str(part), "save": ON})


def _button(text: str, state: dict[str, str]) -> Html:
    data = {f"data_{name}": value for name, value in state.items()}
    return tag("button", text, type="button", cls="btn", data_view=VIEW, **data)


def _save(book: Book, filters: Filters) -> Html:
    """Save the table, and say where it stands. Each fault gets a sentence."""
    texts = book.texts
    try:
        path, lines = saved.save(book.results, book.run.folder, filters)
    except OSError:
        return tag("p", tag("b", texts("all.not_saved")), cls="note", role="alert")
    text = texts.number("all.saved", lines)
    return tag("p", tag("b", text), " ", tag("code", str(path)), cls="note")


def view(book: Book, state: State) -> Html:
    """Show the lines that match. A button saves them to the private folder."""
    texts, filters = book.texts, Filters.of(state, book.texts)
    found = book.results.ask(sql.NUMBER_SQL, **filters.values())[0]
    number = found["genes" if filters.by_gene and found["lines"] else "lines"]
    part = _part(state, number)
    place = {"number": LINES, "first": part * LINES}
    order = sql.GENES_SQL if filters.by_gene else sql.LINES_SQL
    rows = book.results.ask(order, **filters.values(), **place)
    everything = book.results.ask(sql.ALL_SQL)[0]["lines"]
    parts = [
        tag("h1", texts("menu.all"), tabindex="-1"),
        tag("p", texts("all.lead"), cls="lead"),
        _form(book, filters),
        _hidden(book),
    ]
    if state.get("save") == ON:
        parts.append(_save(book, filters))
    match = texts.number("all.match", found["lines"], total=f"{everything:,}")
    if not rows:
        parts += [tag("p", match), tag("p", texts("all.none"), cls="note")]
        return html.join(parts)
    shown = texts(
        "all.shown_genes" if filters.by_gene else "all.shown",
        first=f"{place['first'] + 1:,}",
        last=f"{place['first'] + len(rows):,}",
        number=f"{number:,}",
    )
    made = _genes if filters.by_gene else _lines
    return html.join(
        [
            *parts,
            tag("p", match, " ", shown, cls="soft"),
            made(book, filters, rows),
            tag("div", *_pager(book, filters, part, number), cls="acts"),
        ]
    )
