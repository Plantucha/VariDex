# SPDX-License-Identifier: Apache-2.0
"""The view For the doctor: a list to pick from, and the sheet with the picked ones."""

import time
from collections.abc import Iterator

from varidex.page import cards, gaps, html, notice, one_sql
from varidex.page.book import Book
from varidex.page.filters import ON
from varidex.page.html import Html, go, tag
from varidex.page.one import Change
from varidex.page.results import COPIES, Finding, Row
from varidex.page.server import State
from varidex.page.texts import Texts
from varidex.rules.answer import MET
from varidex.rules.disease import MODES

VIEW = "doctor"
# The browser sends `pick-7` for the change with the number 7.
PICK = "pick-"
# So many diseases of a gene have a line. The sheet counts the others.
DISEASES = 4
# The program answers no rule with this word, for each change.
OPEN = "cannot_tell"
# This tool has a check sum as its version. About shows it.
CHECK_SUMS = ("fastvep_program",)
# The row of the About page with the test of changes of one amino acid.
ONE_AMINO_ACID = 2


def _lines(*parts: str) -> Html:
    """Give each part a line of its own."""
    return tag("div", *(tag("div", part) for part in parts if part))


def _form(book: Book, found: list[Finding], picked: set[str]) -> Html:
    """Show each finding with a box to pick it."""
    texts = book.texts
    rows = [
        tag(
            "label",
            tag(
                "input",
                type="checkbox",
                name=f"{PICK}{one.row['id']}",
                value=ON,
                checked="" if str(one.row["id"]) in picked else None,
            ),
            tag(
                "span",
                tag("b", one.row["gene"] or texts("card.no_gene")),
                " ",
                tag("code", cards.name(one.row)),
                tag("span", cards.diseases(one, texts), cls="soft small"),
            ),
            cards.badges(one.row, texts),
            cls="pick",
        )
        for one in found
    ]
    return tag(
        "form",
        tag("div", *rows, cls="box"),
        tag("p", texts("doctor.private"), cls="small soft after"),
        tag("button", texts("doctor.make"), type="submit", cls="btn"),
        data_ask=VIEW,
    )


def _choose(book: Book, found: list[Finding], picked: set[str]) -> Html:
    """Let the person pick. This part also says how many results the page hides."""
    parts = [cards.head(VIEW, book.texts), notice.box(book, VIEW)]
    if found:
        parts.append(_form(book, found, picked))
    else:
        parts.append(tag("p", notice.absent(book, "doctor.none"), cls="note"))
    return html.join(parts)


def _names(one: Finding, texts: Texts) -> Html:
    """Name the gene and the change, with the transcript and its version."""
    row = one.row
    codes = [
        tag("code", part)
        for name in (row["hgvsc"], row["hgvsp"])
        if name
        for part in str(name).split(":")
    ]
    gene = tag("b", row["gene"] or texts("card.no_gene"))
    return _lines(gene, *codes, tag("code", row["change"]))


def _diseases(one: Finding, texts: Texts) -> Html:
    """Name the diseases of the gene, each with its inheritance."""
    links = one.gene.links
    if not links:
        return _lines(texts("card.no_disease"))
    lines = [
        f"{link.name}, "
        f"{texts(f'doctor.mode.{MODES.get(link.inheritance, "unknown")}')}"
        for link in links[:DISEASES]
    ]
    if more := len(links) - DISEASES:
        lines += [texts("doctor.sheet.more", count=more)] if more > 0 else []
    return _lines(*lines)


def _rules(
    order: list[str], criteria: list[Row], dropped: list[Row], texts: Texts
) -> str:
    """Name each rule that counts, with its strength, in the order of the guideline."""
    left = {one["rule"] for one in dropped}
    met = [one for one in criteria if one["state"] == MET and one["rule"] not in left]
    named = [
        texts(
            "doctor.sheet.rule",
            rule=one["rule"],
            strength=texts(f"strength.{one['strength']}"),
        )
        for one in sorted(met, key=lambda one: order.index(one["rule"]))
    ]
    return ", ".join(named) or texts("doctor.sheet.no_rule")


def _ours(change: Change) -> Html:
    """Give our class, its points and each rule that counts."""
    book, row, texts = change.book, change.row, change.texts
    word = tag("b", cards.our_word(row, texts))
    parts: list[str] = [html.join([word, " ", cards.differs(row, texts)])]
    if row["class"] == "no_class":
        parts.append(texts(f"card.no_class.{row['reason']}"))
    else:
        number = cards.points(row["points"])
        name = "one.point.one" if row["points"] == 1 else "one.point.many"
        parts.append(texts(name, count=number))
        verdict = change.judged("verdicts", one_sql.VERDICT_SQL)[0]
        criteria = change.judged("criteria", one_sql.CRITERIA_SQL)
        order = list(book.results.rulebook.rules)
        parts.append(_rules(order, criteria, verdict["dropped"] or [], texts))
    return _lines(*parts)


def _copies(call: Row, texts: Texts) -> str:
    """Name the copies with the change. A word without a meaning here is unknown."""
    held = call["zygosity"] if call["zygosity"] in COPIES else "unknown"
    return texts(f"doctor.copies.{held}")


def _reads(call: Row, texts: Texts) -> str:
    """Count the reads. A number that the file does not give is never a zero."""
    if call["depth"] is None:
        return texts("doctor.sheet.no_reads")
    depth = f"{call['depth']:,}"
    if call["ad_alt"] is None:
        return texts("doctor.sheet.depth", depth=depth)
    return texts("doctor.sheet.reads", depth=depth, changed=f"{call['ad_alt']:,}")


def _file(change: Change) -> Html:
    """Say how the file shows the change, for each of its lines in the file."""
    texts, results = change.texts, change.book.results
    calls = change.ask(
        one_sql.CALLS_SQL,
        changes=results.files("read", "changes"),
        quality=results.files("read", "quality"),
    )
    parts: list[str] = []
    for call in calls:
        parts += [_copies(call, texts), _reads(call, texts)]
    word = change.row["file"]
    parts.append(texts("doctor.sheet.word", word=texts(f"badge.{word}")))
    if word == "poor":
        parts.append(tag("b", texts("doctor.sheet.poor")))
    return _lines(*parts)


def _table(book: Book, found: list[Finding]) -> Html:
    """Show the picked findings, one for each line."""
    texts, rows = book.texts, []
    for one in found:
        change = Change(book, one.row)
        clinvar: list[str] = [tag("b", cards.clinvar_word(one.row, texts))]
        if one.row["clinvar"] is not None:
            clinvar.append(texts("carrier.stars", stars=one.row["stars"]))
        clinvar.append(texts("card.no_clinvar_note", day=book.clinvar_day))
        rows.append(
            [
                _names(one, texts),
                _diseases(one, texts),
                _lines(*clinvar),
                _ours(change),
                _file(change),
            ]
        )
    heads = ("gene", "disease", "clinvar", "ours", "file")
    return html.table([texts(f"doctor.sheet.{name}") for name in heads], rows, "stack")


def _about(book: Book) -> Iterator[Html]:
    """Give the rules, the limits and the versions behind the findings."""
    texts, rules = book.texts, book.results.rulebook.rules
    names = ", ".join(name for name, rule in rules.items() if rule.use == OPEN)
    result = texts.rows("about.numbers.rows")[ONE_AMINO_ACID][1]
    yield tag("h2", texts("doctor.rules.head"))
    yield tag("p", texts("doctor.rules.made", rules=book.run.rules, names=names))
    often = texts("doctor.rules.often", result=result)
    yield tag("p", often, " ", texts("doctor.rules.gene"))
    yield tag("h2", texts("doctor.limits.head"))
    yield tag("ul", *(tag("li", line) for line in texts.row("doctor.limits.list")))
    yield gaps.later("doctor", book)
    yield tag("p", tag("b", texts("doctor.not_complete")), cls="absent")
    versions = []
    for name, version in book.run.versions("databases").items():
        known = f"source.{name}"
        title = texts.row(known)[0] if texts.has(known) else name
        short = version.split(" ")[0]
        versions.append(texts("doctor.versions.part", name=title, version=short))
    versions += [
        (
            version.replace(" ", ": ")
            if version.startswith(name)
            else texts("doctor.versions.part", name=name, version=version)
        )
        for name, version in book.run.versions("tools").items()
        if name not in CHECK_SUMS
    ]
    yield tag("h2", texts("doctor.versions.head"))
    yield tag("p", "; ".join(versions), cls="small")


def _sheet(book: Book, found: list[Finding]) -> Html:
    """Make the sheet. It does not tell of a result that the pages hide.

    The button to print has no effect until the part about the unread genes is there.
    """
    texts = book.texts
    day = time.strftime("%Y-%m-%d")
    again = {f"{PICK}{one.row['id']}": ON for one in found}
    buttons = (
        tag(
            "button",
            texts("doctor.print"),
            type="button",
            cls="btn",
            id="print-button",
            disabled="",
        ),
        go(texts("doctor.again"), VIEW, again=ON, **again),
        tag("span", texts("doctor.waits"), cls="small soft"),
    )
    notes = [
        tag("p", tag("b", texts(f"doctor.sheet.{name}_head")), " ", text)
        for name in ("no_report", "only")
        for text in [texts(f"doctor.sheet.{name}")]
    ]
    return tag(
        "div",
        tag("div", *buttons, cls="acts screen"),
        tag("h1", texts("doctor.sheet.title"), tabindex="-1"),
        tag("p", texts("doctor.sheet.run", run=book.run.name, day=day), cls="soft"),
        tag("div", *notes, cls="note"),
        tag("h2", texts("doctor.sheet.picked")),
        _table(book, found),
        *_about(book),
        cls="sheet",
    )


def view(book: Book, state: State) -> Html:
    """Show the list, or the sheet when each picked change is one that a view can show.

    A number that no view can show gives the list again. So nothing that the person
    picked leaves the sheet in silence, and the page does not tell a hidden change from
    an unknown one.
    """
    found = book.results.findings()
    picked = {name.removeprefix(PICK) for name in state if name.startswith(PICK)}
    shown = [one for one in found if str(one.row["id"]) in picked]
    if not picked or len(shown) < len(picked) or state.get("again") == ON:
        return _choose(book, found, picked)
    return _sheet(book, shown)
