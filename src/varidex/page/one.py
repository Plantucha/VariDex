# SPDX-License-Identifier: Apache-2.0
"""The view One change: both classes, each rule, ClinVar and what the file shows."""

from collections.abc import Iterator
from itertools import groupby

from varidex.page import cards, html, notice, one_sql, reasons
from varidex.page.book import Book
from varidex.page.filters import Filters
from varidex.page.html import Html, tag
from varidex.page.results import Finding, Row, copies
from varidex.page.server import State, UnknownViewError
from varidex.page.texts import Texts
from varidex.rules.disease import MODES

# So many entries and papers stand on the page at once. The others open with a click.
ENTRIES, PAPERS = 20, 30
# A man has one X and one Y, so the number of copies is not two for each person.
ONE_COPY = ("chrX", "chrY")
# The views with a link to this one.
PLACES = ("start", "serious", "carrier", "all")
# A number with more digits is no number of a row.
DIGITS = 12


class Change:
    """One change that a view can show, and each table that knows it."""

    def __init__(self, book: Book, row: Row) -> None:
        """Keep the row. Read nothing."""
        self.book, self.row, self.texts = book, row, book.texts
        self.gene = book.results.gene(row["gene_id"])
        self._place = {name: row[name] for name in ("chrom", "pos", "ref", "alt")}

    def ask(self, order: str, **values: object) -> list[Row]:
        """Ask for the rows of this change."""
        return self.book.results.ask(order, **self._place, **values)

    def judged(self, table: str, order: str) -> list[Row]:
        """Ask a table of the rules for the rows of this change in this gene."""
        files = self.book.results.files("rules", table)
        return self.ask(order, files=files, gene_id=self.row["gene_id"])


def _head(one: Change) -> Iterator[Html]:
    """Name the change, its diseases and its two badges."""
    texts, row = one.texts, one.row
    held = Finding(row, one.gene, copies(row["calls"]), "", first=False)
    gene = row["gene"] or texts("card.no_gene")
    short, long = cards.effect(row, texts)
    yield tag("h1", texts("one.title", gene=gene, effect=short), tabindex="-1")
    yield tag("p", cards.diseases(held, texts), cls="lead")
    names = [tag("code", row["change"])]
    for name, value in (("transcript", row["hgvsc"]), ("protein", row["hgvsp"])):
        if value:
            shown = tag("code", value)
            names.append(tag("span", texts(f"one.{name}"), " ", shown))
    yield tag("p", *names, cls="names small")
    yield cards.badges(row, texts, cards.differs(row, texts))
    yield tag("p", texts(f"card.copies.{held.copies}"), " ", long, cls="after")


def _classes(one: Change) -> Iterator[Html]:
    """Show the class of ClinVar beside ours, and say why they can differ."""
    texts, row = one.texts, one.row
    both = (
        ("clinvar", cards.clinvar_word(row, texts), cards.clinvar_note(one.book, row)),
        ("ours", cards.our_word(row, texts), cards.our_note(one.book, row)),
    )
    yield tag(
        "div",
        *(
            tag(
                "div",
                tag("h2", texts(f"card.{name}"), cls="low"),
                tag("strong", word),
                tag("div", note, cls="small soft"),
                cls="card",
            )
            for name, word, note in both
        ),
        cls="two",
    )
    if row["differs"]:
        head = tag("b", texts("one.differ_head"))
        yield tag("p", head, " ", texts("one.differ"), cls="note")
    if row["class"] == "uncertain":
        yield tag("p", tag("b", texts("card.not_harmless")))


def _notes(one: Change, verdict: Row) -> Iterator[Html]:
    """Give the facts of this gene that the general rules do not know."""
    texts, row = one.texts, one.row
    if row["special_rules_exist"]:
        yield tag("p", texts("one.special"))
    if verdict["stronger_elsewhere"]:
        yield tag("p", texts("one.stronger"))
    if texts.has(f"one.gene.{row['gene']}"):
        yield tag("p", texts(f"one.gene.{row['gene']}"))


def _rules(one: Change, verdict: Row) -> Html:
    """Show how the rules came to the class, or why there is none."""
    if one.row["class"] == "no_class":
        reason = one.texts(f"card.no_class.{one.row['reason']}")
        return html.join(
            [
                tag("h2", one.texts("one.points")),
                tag("p", one.texts("one.no_class", reason=reason)),
            ]
        )
    criteria = one.judged("criteria", one_sql.CRITERIA_SQL)
    return reasons.view(
        one.book.results.rulebook,
        one.row,
        criteria,
        verdict["dropped"] or [],
        one.texts,
    )


def _diseases(one: Change) -> Iterator[Html]:
    """Name each disease with a proven link to the gene."""
    texts = one.texts
    yield tag("h2", texts("one.diseases"))
    if not one.gene.links:
        yield tag("p", texts("one.no_disease"))
        return
    heads = [texts(f"one.{name}") for name in ("disease", "copies", "link")]
    rows = [
        [
            link.name,
            texts(f"one.mode.{MODES.get(link.inheritance, 'unknown')}"),
            f"{link.classification}, {texts(f'one.sources.{link.source}')}",
        ]
        for link in one.gene.links
    ]
    yield html.table(heads, rows, "stack")


def _entries(one: Change) -> Iterator[Html]:
    """Show who sent each entry of ClinVar."""
    texts, book = one.texts, one.book
    clinvar = book.results.files("annotate", "clinvar")
    sent = book.results.databases["clinvar-submissions"] / "submissions.parquet"
    rows = one.ask(one_sql.ENTRIES_SQL, files=clinvar, submissions=str(sent))
    if not rows:
        yield tag("p", texts("one.clinvar_empty"))
        return
    heads = [texts(f"one.{name}") for name in ("sender", "says", "day", "review")]
    cells = [
        [
            row["submitter"],
            row["says"],
            str(row["evaluated"] or texts("one.no_day")),
            row["review"],
        ]
        for row in rows
    ]
    yield html.table(heads, cells[:ENTRIES], "stack")
    if older := cells[ENTRIES:]:
        title = tag("summary", texts.number("one.older", len(older)))
        yield tag("details", title, html.table(heads, older, "stack"))


def _papers(one: Change) -> Iterator[Html]:
    """Name the papers by their numbers, and never as links."""
    texts, book = one.texts, one.book
    clinvar = book.results.files("annotate", "clinvar")
    papers = book.results.databases["clinvar-submissions"] / "papers.parquet"
    rows = one.ask(one_sql.PAPERS_SQL, files=clinvar, papers=str(papers))
    for source, group in groupby(rows, lambda row: str(row["source"])):
        numbers = [row["number"] for row in group]
        shown = ", ".join(numbers[:PAPERS])
        yield tag("p", texts(f"one.papers.{source}", numbers=shown), cls="small after")
        if more := numbers[PAPERS:]:
            title = tag("summary", texts.number("one.more_papers", len(more)))
            yield tag("details", title, tag("p", ", ".join(more), cls="small"))
    if rows:
        yield tag("p", texts("one.papers_note"), cls="small soft")


def _clinvar(one: Change) -> Iterator[Html]:
    """Show what ClinVar has for this change."""
    texts = one.texts
    yield tag("h2", texts("one.clinvar"))
    if one.row["clinvar"] is None:
        yield tag("p", texts("one.clinvar_none"))
        return
    stars = reasons.number(one.book.results.rulebook.limits["clinvar.stars"].value)
    yield tag("p", texts("one.clinvar_own", clinvar_stars=stars), cls="soft")
    yield from _entries(one)
    yield from _papers(one)


def _score(value: float | None, texts: Texts) -> str:
    """Write a score. One that is absent never becomes a zero."""
    return texts("one.no_score") if value is None else reasons.number(value)


def _share(found: Row, texts: Texts) -> str:
    """Say how many gene copies in gnomAD have the change."""
    if found["state"] == "filtered":
        return texts("one.filtered")
    if found["state"] == "found":
        return texts(
            "one.share_found",
            share=reasons.number(found["af"], share=True),
            changed=f"{found['ac']:,}",
            read=f"{found['read']:,}",
        )
    if found["state"] == "absent_and_read":
        return texts("one.share_none")
    reason = found["not_read_reason"] or "not_read_in_gnomad"
    return texts("one.share_not_known", reason=texts(f"why.{reason}"))


def _public(one: Change, verdict: Row) -> Iterator[Html]:
    """Show the numbers of the public tables, also those that no rule needed."""
    texts, row = one.texts, one.row
    files = one.book.results.files("annotate", "evidence")
    found = one.ask(one_sql.PUBLIC_SQL, files=files)[0]
    single = row["chrom"] in ONE_COPY
    unknown = texts("one.not_known")
    read = found["read"] if single or not found["read"] else found["read"] // 2
    each = found["each"] if found["state"] == "found" else None
    if found["state"] == "absent_and_read":
        each = 0
    rows = [
        [
            texts("one.read_copies" if single else "one.read_people"),
            unknown if read is None else f"{read:,}",
        ],
        [texts("one.share"), _share(found, texts)],
        [texts("one.each"), unknown if each is None else f"{each:,}"],
        *(
            [texts(f"one.{name}"), _score(value, texts)]
            for name, value in (
                ("revel", verdict["revel"]),
                ("spliceai", found["spliceai"]),
                ("phylop", found["phylop"]),
            )
        ),
    ]
    yield tag("h2", texts("one.public"))
    yield html.table([texts("one.fact"), texts("one.value")], rows, "facts-table")


def _call(call: Row, texts: Texts) -> list[list[str]]:
    """Say how the file shows the change in one line."""
    unknown = texts("one.not_known")
    held = call["zygosity"] or call["zygosity_reason"] or "unknown"
    reads = unknown if call["depth"] is None else f"{call['depth']:,}"
    if call["depth"] is not None and call["ad_alt"] is not None:
        reads = texts("one.reads_both", depth=reads, changed=f"{call['ad_alt']:,}")
    mark = {True: "one.marks.good", False: "one.marks.bad"}.get(call["filter_pass"])
    regions = [texts(f"one.regions.{name}") for name in call["hard_regions"] or ()]
    return [
        [texts("one.held"), texts(f"one.zygosity.{held}")],
        [texts("one.reads"), reads],
        [texts("one.quality"), unknown if call["gq"] is None else str(call["gq"])],
        [texts("one.mark"), texts(mark) if mark else unknown],
        [texts("one.region"), ", ".join(regions) or texts("one.no_region")],
    ]


def _file(one: Change) -> Iterator[Html]:
    """Show each line of the file with this change."""
    texts, results = one.texts, one.book.results
    calls = one.ask(
        one_sql.CALLS_SQL,
        changes=results.files("read", "changes"),
        quality=results.files("read", "quality"),
    )
    yield tag("h2", texts("one.file"))
    yield tag("p", texts.number("one.call", len(calls)), cls="soft")
    heads = [texts("one.fact"), texts("one.value")]
    for call in calls:
        yield html.table(heads, _call(call, texts), "facts-table")


def _back(book: Book, state: State) -> tuple[str, Html]:
    """Make the link to the view that the person came from, with its filters."""
    asked = state.get("back")
    view = asked if isinstance(asked, str) and asked in PLACES else "start"
    text = book.texts("one.back", view=book.texts(f"menu.{view}"))
    kept = Filters.of(state, book.texts).picked if view == "all" else {}
    return view, tag("p", html.go(text, view, **kept))


def view(book: Book, state: State) -> Html:
    """Show one change. A hidden one gives the notice, and the notice does not name it.

    Raises:
        UnknownViewError: The run has no such change.
    """
    back, link = _back(book, state)
    asked = str(state.get("id", ""))
    if not (asked.isascii() and asked.isdigit()) or len(asked) > DIGITS:
        raise UnknownViewError
    found = book.results.ask(one_sql.ROW_SQL, id=int(asked))
    if not found:
        if book.results.ask(one_sql.HIDDEN_SQL, id=int(asked)):
            return notice.view(book, {"back": back})
        raise UnknownViewError
    one = Change(book, found[0])
    verdict = one.judged("verdicts", one_sql.VERDICT_SQL)[0]
    return html.join(
        [
            link,
            *_head(one),
            *_classes(one),
            *_notes(one, verdict),
            _rules(one, verdict),
            *_diseases(one),
            *_clinvar(one),
            *_public(one, verdict),
            *_file(one),
        ]
    )
