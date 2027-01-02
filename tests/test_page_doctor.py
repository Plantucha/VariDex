# SPDX-License-Identifier: Apache-2.0
"""The view For the doctor: what a person can pick, and what the sheet then says."""

import re
import time
from dataclasses import replace

import duckdb
import pytest
from page_reader import Shown, only

from varidex.page import doctor, results, texts, views
from varidex.page.book import Book
from varidex.page.results import Gene, Row
from varidex.rules import rulebook
from varidex.rules.disease import Link

TEXTS = texts.load()
HIDDEN = "MADEUP3"
WAYS = {"AD": "dominant", "AR": "recessive"}


def numbers(page: str) -> list[int]:
    """Return the changes that the list offers."""
    return [int(name) for name in re.findall(r'name="pick-(\d+)"', page)]


def sheet(book: Book, *picked: int, **other: str) -> str:
    """Return the page for these picked changes."""
    return doctor.view(book, {f"pick-{one}": "on" for one in picked} | other)


def cells(page: str) -> list[list[list[str]]]:
    """Return the texts of each cell of the sheet, line by line."""
    return [
        [
            Shown(cell).parts
            for cell in re.findall(r"<td data-l=.*?</td>", line, re.DOTALL)
        ]
        for line in re.findall(r"<tr><td.*?</tr>", page, re.DOTALL)
    ]


def hidden_number(book: Book) -> int:
    """Return the number of the hidden finding."""
    (row,) = book.results.ask("SELECT id FROM rows WHERE hidden AND finding")
    return int(row["id"])


def test_list_offers_each_finding(book: Book) -> None:
    """Each finding has one box with no mark, and no other change has one."""
    page = doctor.view(book, {})
    found = book.results.findings()
    assert numbers(page) == [one.row["id"] for one in found]
    assert "checked" not in page
    assert only(Shown(page).parts, "hide one result.")
    assert 'data-ask="doctor"' in page


def test_sheet_shows_what_the_person_picked(book: Book) -> None:
    """The sheet holds the picked changes only, and it says so."""
    found = book.results.findings()
    first, other = found[0].row, found[-1].row
    page = sheet(book, other["id"], first["id"])
    lines = cells(page)
    assert [line[0][-1] for line in lines] == [first["change"], other["change"]]
    parts = Shown(page).parts
    assert only(parts, "This sheet shows only what the person picked.")
    assert only(parts, "The file can hold more findings.")
    assert only(parts, "This is no laboratory report.")
    assert only(parts, "A clinical laboratory must confirm each finding")


def test_line_equals_the_tables(book: Book) -> None:
    """Each fact of a line stands in the tables of the run."""
    for one in book.results.findings():
        row = one.row
        ((names, diseases, clinvar, ours, file),) = cells(sheet(book, row["id"]))
        codes = [*row["hgvsc"].split(":"), *(row["hgvsp"] or "").split(":")]
        assert names == [row["gene"], *filter(None, codes), row["change"]]
        ways = [f"{link.name}, {WAYS[link.inheritance]}" for link in one.gene.links]
        assert diseases == ways
        assert clinvar == [
            row["clinvar"].replace("_", " "),
            f"{row['stars']} of 4 stars",
            f"ClinVar of {book.clinvar_day}",
        ]
        rules = counting(book, row)
        unit = "point" if row["points"] == 1 else "points"
        assert ours[0] == row["class"].capitalize()
        assert ("differs" in ours) is row["differs"]
        assert ours[-2:] == [f"{row['points']} {unit}", rules or "no rule counts"]
        (call,) = calls(book, row)
        assert file[0] == "one copy"
        assert file[1] == f"{call['depth']} reads, {call['ad_alt']} with the change"
        assert file[2] == f"The file shows it: {row['file']}"
        assert ("Confirm the change first." in file) is (row["file"] == "poor")


def counting(book: Book, row: Row) -> str:
    """Return the rules that count, from the sum of their points."""
    made = duckdb.execute(
        "SELECT c.rule || ' ' || replace(c.strength, '_', ' ') AS word FROM "
        "read_parquet(?) c JOIN read_parquet(?) v USING (chrom, pos, ref, alt, gene_id)"
        " WHERE c.state = 'met' AND concat_ws('-', chrom, pos, ref, alt) = ?"
        " AND NOT coalesce(list_contains("
        "list_transform(v.dropped, lambda x: x.rule), c.rule), false)",
        [
            book.results.files("rules", "criteria"),
            book.results.files("rules", "verdicts"),
            row["change"],
        ],
    ).fetchall()
    order = list(book.results.rulebook.rules)
    return ", ".join(
        sorted((word for (word,) in made), key=lambda w: order.index(w.split()[0]))
    )


def calls(book: Book, row: Row) -> list[Row]:
    """Return the lines of the file with this change."""
    return book.results.ask(
        "SELECT depth, ad_alt FROM read_parquet($files)"
        " WHERE concat_ws('-', chrom, pos, ref, alt) = $change",
        files=book.results.files("read", "changes"),
        change=row["change"],
    )


def test_hidden_change_looks_like_an_unknown_one(book: Book) -> None:
    """A picked number that no view can show gives the list again, with the marks."""
    hidden, shown = hidden_number(book), book.results.findings()[0].row["id"]
    pages = [sheet(book, shown, one) for one in (hidden, 99_999)]
    assert pages[0] == pages[1]
    assert HIDDEN not in pages[0]
    assert re.findall(r'name="pick-(\d+)" value="on" checked', pages[0]) == [str(shown)]
    answer = views.Views(book)
    opened = answer({"view": "doctor", "hidden": "show", f"pick-{hidden}": "on"})
    assert HIDDEN in opened["main"]
    assert HIDDEN not in opened["title"]


def test_sheet_does_not_tell_of_a_hidden_result(book: Book) -> None:
    """A doctor gets no word about a result that the person did not open."""
    number = book.results.findings()[0].row["id"]
    closed = sheet(book, number)
    assert "hide" not in closed
    assert HIDDEN not in closed
    book.results.open(on=True)
    assert sheet(book, number) == closed


def test_pick_again_keeps_the_marks(book: Book) -> None:
    """The link of the sheet opens the list with the same marks."""
    first, second = (one.row["id"] for one in book.results.findings()[:2])
    page = sheet(book, first, second)
    link = f'data-again="on" data-pick-{first}="on" data-pick-{second}="on"'
    assert link in page
    again = sheet(book, first, second, again="on")
    assert again.count("checked") == 2
    assert len(numbers(again)) == len(book.results.findings())


def test_no_finding(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty list says what it leaves out, and it offers no sheet."""
    monkeypatch.setattr(book.results, "findings", list)
    page = doctor.view(book, {})
    assert TEXTS("doctor.none_hidden") in Shown(page).parts
    assert "<form" not in page
    book.results.open(on=True)
    assert TEXTS("doctor.none") in Shown(doctor.view(book, {})).parts


def test_rules_and_versions(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sheet names the open rules, the test, the day and each version."""
    monkeypatch.setattr(time, "strftime", lambda _: "2031-02-03")
    page = sheet(book, book.results.findings()[0].row["id"])
    parts = Shown(page).parts
    rules = rulebook.load().rules
    unknown = [name for name, rule in rules.items() if rule.use == "cannot_tell"]
    assert only(parts, f"cannot answer {', '.join(unknown)}.")
    assert only(parts, "called only 205 of 3,601 (5.7 %) harmful.")
    assert only(parts, "sheet of 2031-02-03. Reference GRCh38.")
    (versions,) = [part for part in parts if part.count(";") > 9]
    for name, version in book.run.versions("databases").items():
        title = TEXTS.row(f"source.{name}")[0]
        assert f"{title}: {version.split(' ')[0]}" in versions.split("; ")
    for name, version in book.run.versions("tools").items():
        known = f"{name}: {version.removeprefix(name).strip()}"
        assert (known in versions.split("; ")) is (name != "fastvep_program")


def test_absent_facts(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fact that is absent gets a word, and never a zero."""
    one = book.results.findings()[0]
    links = tuple(
        Link(f"MONDO:{at}", "XX", "Definitive", f"Condition {at}", "clingen")
        for at in range(6)
    )
    rows = {
        "clinvar": None, "stars": None, "side": None, "class": "no_class",
        "reason": "outside_the_main_transcript", "points": None, "differs": False,
        "gene": None, "hgvsc": None, "hgvsp": None,
    }  # fmt: skip
    made = replace(
        one, row={**one.row, **rows}, gene=Gene(links, frozenset(), one.gene.notice)
    )
    monkeypatch.setattr(book.results, "findings", lambda: [made])
    ((names, diseases, clinvar, ours, _),) = cells(sheet(book, one.row["id"]))
    assert names == ["no gene", one.row["change"]]
    assert diseases[0] == "Condition 0, inheritance not known"
    assert diseases[4:] == ["and 2 more"]
    assert clinvar == ["No entry", f"ClinVar of {book.clinvar_day}"]
    assert ours == ["No class", " ", "outside the main transcript of the gene"]
    made = replace(made, gene=Gene((), frozenset(), one.gene.notice))
    ((_, diseases, *_),) = cells(sheet(book, one.row["id"]))
    assert diseases == ["no proven link to a disease"]


@pytest.mark.parametrize(
    ("call", "said"),
    [
        ({"depth": None, "ad_alt": None}, "number of reads not known"),
        ({"depth": None, "ad_alt": 4}, "number of reads not known"),
        ({"depth": 1200, "ad_alt": None}, "1,200 reads"),
        ({"depth": 9, "ad_alt": 0}, "9 reads, 0 with the change"),
    ],
)
def test_reads(call: Row, said: str) -> None:
    """A number of reads that the file does not give is no zero."""
    assert doctor._reads(call, TEXTS) == said


def test_rules_that_count() -> None:
    """A rule that is open, not met or dropped has no place on the sheet."""
    order = ["PVS1", "PM2", "PP3", "BP4"]
    rows: list[Row] = [
        {"rule": "PP3", "state": "met", "strength": "supporting"},
        {"rule": "PM2", "state": "met", "strength": "moderate"},
        {"rule": "BP4", "state": "not_met", "strength": None},
        {"rule": "PVS1", "state": "met", "strength": "very_strong"},
    ]
    said = doctor._rules(order, rows, [{"rule": "PP3"}], TEXTS)
    assert said == "PVS1 very strong, PM2 moderate"
    left = [{"rule": name} for name in order]
    assert doctor._rules(order, rows, left, TEXTS) == "no rule counts"


def test_copies_have_a_text() -> None:
    """Each word of the file for the copies has a text, and no other word has one."""
    assert set(TEXTS.names("doctor.copies")) == {*results.COPIES, "unknown"}
    assert doctor._copies({"zygosity": "hom"}, TEXTS) == "both copies"
    for word in (None, "half_called"):
        assert doctor._copies({"zygosity": word}, TEXTS) == "number of copies not known"


@pytest.mark.parametrize(("number", "last"), [(4, "D3, dominant"), (5, "and 1 more")])
def test_most_diseases(book: Book, number: int, last: str) -> None:
    """The sheet names four diseases and counts the other ones."""
    links = tuple(Link(f"M:{x}", "AD", "Definitive", f"D{x}", "x") for x in range(5))
    first = book.results.findings()[0]
    one = replace(first, gene=replace(first.gene, links=links[:number]))
    lines = Shown(doctor._diseases(one, TEXTS)).parts
    assert (len(lines), lines[-1]) == (number, last)


def test_button_to_print_waits(book: Book) -> None:
    """The sheet opens with a button that has no effect yet, and it says why."""
    page = sheet(book, book.results.findings()[0].row["id"])
    (button,) = re.findall(r'<button[^>]*id="print-button"[^>]*>', page)
    assert 'disabled=""' in button
    assert only(Shown(page).parts, TEXTS("doctor.waits"))
