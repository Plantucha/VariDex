# SPDX-License-Identifier: Apache-2.0
"""The view All changes: filters, parts, the hidden change and the saved table."""

import csv
import os
import re
import stat
import time
from pathlib import Path

import pytest
from page_reader import Shown, only

from varidex.page import changes, filters, one, saved, texts, views
from varidex.page.book import Book
from varidex.page.filters import Filters
from varidex.page.results import Row
from varidex.page.server import UnknownViewError
from varidex.rules import rulebook

TEXTS = texts.load()
HIDDEN = "MADEUP3"


def visible(book: Book) -> list[Row]:
    """Return each line that the page can show."""
    return book.results.ask("SELECT * FROM visible ORDER BY id")


def shown(page: str) -> list[int]:
    """Return the numbers of the changes with a link."""
    return [int(name) for name in re.findall(r'data-view="one" data-id="(\d+)"', page)]


def files(book: Book) -> list[Path]:
    """Return the tables that the page saved."""
    return sorted((book.run.folder / saved.FOLDER).glob("*"))


def save(book: Book, **state: object) -> list[dict[str, str]]:
    """Save a table, and read its lines."""
    before = set(files(book))
    changes.view(book, {"save": "on", **state})
    (made,) = set(files(book)) - before
    with made.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@pytest.mark.parametrize(
    "state",
    [
        {"class": "uncertain"},
        {"class": "benign"},
        {"evidence": "strong"},
        {"file": "poor"},
        {"differs": "on"},
        {"gene": "madeup2"},
        {"gene": "MADEUP1", "differs": "on", "evidence": "moderate"},
        {},
    ],
)
def test_filters(book: Book, state: dict[str, str]) -> None:
    """The lines are those of the table `visible` that have each picked word."""
    wanted = [
        row
        for row in visible(book)
        if all(
            (
                row["differs"]
                if name == "differs"
                else str(row[name]).lower() == word.lower()
            )
            for name, word in state.items()
        )
    ]
    page = changes.view(book, state)
    assert wanted
    assert shown(page) == [row["id"] for row in wanted]
    count = TEXTS.number("all.match", len(wanted), total=str(len(visible(book))))
    assert only(Shown(page).parts, count)
    assert [line["change"] for line in save(book, **state)] == [
        row["change"] for row in wanted
    ]


def test_effect_finds_each_effect_of_its_name(book: Book) -> None:
    """One short name can stand for more effects, and the filter finds them all."""
    groups = filters.effects(TEXTS)
    names = [TEXTS.row(f"effect.{first}")[0] for first in groups]
    assert len(names) == len(set(names))
    assert sorted(code for codes in groups.values() for code in codes) == sorted(
        TEXTS.names("effect")
    )
    found = 0
    for first, codes in groups.items():
        rows = [row["id"] for row in visible(book) if row["effect"] in codes]
        assert shown(changes.view(book, {"effect": first})) == rows
        found += len(rows)
    assert found == len(visible(book))


def test_gene_with_a_star(book: Book) -> None:
    """A name finds its own gene only. With a star it finds each longer name too."""
    assert shown(changes.view(book, {"gene": "MADEUP"})) == []
    assert len(shown(changes.view(book, {"gene": " madeup* "}))) == len(visible(book))
    assert shown(changes.view(book, {"gene": "%"})) == []


@pytest.mark.parametrize(
    "other", [{}, {"differs": "on"}, {"genes": "on"}, {"save": "on"}]
)
def test_hidden_gene_looks_like_an_unknown_one(
    book: Book, other: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A filter by the hidden gene gives the same page as one by a gene of no file."""
    monkeypatch.setattr(saved, "_new", _fixed)
    answer = views.Views(book)
    pages = [
        str(answer({"view": "all", "gene": gene, **other})).replace(gene, "GENE")
        for gene in (HIDDEN, "MADEUP9")
    ]
    assert pages[0] == pages[1]
    assert "0 of 9 lines match." in pages[0]
    assert "hides one line" in pages[0]
    answer({"view": "start", "hidden": "show"})
    opened = str(answer({"view": "all", "gene": HIDDEN}))
    assert "1 of 10 lines matches." in opened
    assert "now shows one line" in opened


def _fixed(folder: Path) -> tuple[Path, int]:
    """Give each saved table the same name."""
    path = folder / "changes-made-up.csv"
    path.unlink(missing_ok=True)
    return path, os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)


def test_saved_table_leaves_the_hidden_change_out(book: Book) -> None:
    """The file holds the hidden change only after the person opened the notice."""
    assert HIDDEN not in str(save(book))
    assert HIDDEN not in str(save(book, genes="on"))
    book.results.open(on=True)
    assert HIDDEN in str(save(book))
    assert HIDDEN in str(save(book, genes="on"))


def test_saved_table_is_private(book: Book) -> None:
    """Only the owner can read the file, and its name tells no filter."""
    before = set(files(book))
    page = changes.view(book, {"gene": "MADEUP2", "save": "on"})
    (made,) = set(files(book)) - before
    assert stat.S_IMODE(made.stat().st_mode) == 0o600
    assert stat.S_IMODE(made.parent.stat().st_mode) == 0o700
    assert only(Shown(page).parts, str(made))
    assert only(Shown(page).parts, TEXTS.number("all.saved", 2))
    assert "MADEUP" not in made.name


def test_saved_values_are_those_of_the_table(book: Book) -> None:
    """Each column of the file has its own value, and absent stays empty."""
    same = {"gene": "gene", "clinvar": "clinvar", "clinvar_stars": "stars"}
    same |= {"varidex_class": "class", "varidex_points": "points", "file": "file"}
    same |= {"evidence": "evidence", "effect": "effect", "hgvsc": "hgvsc"}
    lines = save(book)
    for line, row in zip(lines, visible(book), strict=True):
        for name, column in same.items():
            assert line[name] == ("" if row[column] is None else str(row[column]))
    assert "" in {line["clinvar_stars"] for line in lines}


def test_two_tables_in_one_second(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second table gets a name of its own and replaces nothing."""
    monkeypatch.setattr(time, "strftime", lambda _: "now")
    assert len(save(book)) == 9
    assert len(save(book, gene="MADEUP2")) == 2
    names = [path.name for path in files(book) if "now" in path.name]
    assert names == ["changes-now-2.csv", "changes-now.csv"]


def test_empty_table_has_its_head_only(book: Book) -> None:
    """A filter with no match still gives the file that the person asked for."""
    assert save(book, gene="MADEUP9") == []


def test_fault_leaves_no_part(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """A disk that is full gives a sentence, and no half of a table stays."""
    before = files(book)

    def stop(*_: object, **__: object) -> object:
        yield [("change",)]
        raise OSError("full")

    monkeypatch.setattr(book.results, "stream", stop)
    page = changes.view(book, {"save": "on"})
    assert TEXTS("all.not_saved") in Shown(page).parts
    assert files(book) == before
    assert len(shown(page)) == 9


def test_one_line_for_each_gene(book: Book) -> None:
    """A gene has its counts, and its name opens the changes of this gene."""
    page = changes.view(book, {"genes": "on", "differs": "on"})
    lines = sum(row["differs"] for row in visible(book))
    assert only(Shown(page).parts, TEXTS.number("all.match", lines, total="9"))
    wanted: dict[str, list[Row]] = {}
    for row in visible(book):
        if row["differs"]:
            wanted.setdefault(row["gene"], []).append(row)
    cells = [Shown(line).parts for line in re.findall(r"<tr><td.*?</tr>", page)]
    harmful = {"pathogenic", "likely_pathogenic"}
    assert cells == [
        [
            gene,
            str(len(rows)),
            str(sum(row["side"] == "harmful" for row in rows)),
            str(sum(row["class"] in harmful for row in rows)),
            str(len(rows)),
        ]
        for gene, rows in sorted(wanted.items())
    ]
    assert 'data-view="all" data-differs="on" data-gene="MADEUP1"' in page


def test_parts(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The parts follow each other, and each line stands in one of them."""
    monkeypatch.setattr(changes, "LINES", 4)
    pages = [changes.view(book, {"part": str(part)}) for part in range(3)]
    assert [len(shown(page)) for page in pages] == [4, 4, 1]
    assert [id_ for page in pages for id_ in shown(page)] == [
        row["id"] for row in visible(book)
    ]
    assert only(Shown(pages[1]).parts, "Lines 5 to 8 of 9.")
    steps = [re.findall(r'data-view="all" data-part="(\d)">', page) for page in pages]
    assert steps == [["1"], ["0", "2"], ["1"]]
    odd: list[tuple[object, int]] = [("7", 2), ("9" * 30, 2), (None, 0), ("-1", 0)]
    monkeypatch.setattr(changes, "LINES", 9)
    full = changes.view(book, {"part": "1"})
    assert len(shown(full)) == 9
    assert not re.findall(r'data-view="all" data-part="\d">', full)
    monkeypatch.setattr(changes, "LINES", 4)
    for word, number in [*odd, ("x", 0), (2, 0), ("\N{SUPERSCRIPT TWO}", 0)]:
        assert changes.view(book, {"part": word}) == pages[number]


def test_buttons_keep_the_filters(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """The next part, the saved table and a change all lead back to the same filter."""
    monkeypatch.setattr(changes, "LINES", 1)
    state = {"gene": "MADEUP1", "class": "uncertain"}
    page = changes.view(book, state)
    kept = 'data-gene="MADEUP1" data-class="uncertain"'
    assert f'data-back="all" {kept}' in page
    assert f'data-view="all" {kept} data-part="1"' in page
    assert f'data-view="all" {kept} data-part="0" data-save="on"' in page
    number = str(shown(page)[0])
    change = one.view(book, {"id": number, "back": "all", **state})
    assert f'data-view="all" {kept}' in change
    assert "data-gene" not in one.view(book, {"id": number, "back": "start", **state})


def test_form_shows_what_is_picked(book: Book) -> None:
    """The form keeps the picked words, and a name with signs adds no element."""
    page = changes.view(book, {"gene": '"><b>x', "file": "clear", "differs": "on"})
    assert 'value="&quot;&gt;&lt;b&gt;x"' in page
    assert re.findall(r'<option value="(\w*)" selected="">', page) == ["clear"]
    assert re.findall(r'name="(\w+)" value="on" checked=""', page) == ["differs"]
    assert TEXTS("all.none") in Shown(page).parts


@pytest.mark.parametrize(
    "state",
    [
        {"class": "harmless"},
        {"effect": "missense"},
        {"evidence": "clear"},
        {"file": 1},
        {"gene": "M" * 41},
        {"gene": ["MADEUP1"]},
        {"genes": "yes"},
        {"differs": True},
    ],
)
def test_unknown_word(book: Book, state: dict[str, object]) -> None:
    """A word that the page does not offer gives no table with too many lines."""
    with pytest.raises(UnknownViewError):
        changes.view(book, state)


def test_classes_are_those_of_the_rules() -> None:
    """The filter offers each class of the rules file, from the highest one."""
    names = [name for name, _ in rulebook.load().classes]
    assert [*names, "benign", "no_class"] == list(filters.CLASSES)


def test_filters_without() -> None:
    """A link can leave one filter out and set another one."""
    made = Filters({"gene": "A*", "genes": "on"}, None)
    assert made.without("genes", gene="AB") == {"gene": "AB"}
    assert made.values()["gene"] == "A"
    assert Filters({"gene": "*"}, None).values()["gene"] is None


def test_note_only_while_a_change_is_hidden(
    book: Book, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no hidden change no note stands there. With one it has its number."""
    for number in (0, 1):
        monkeypatch.setattr(book.results, "hidden", lambda n=number: {"lines": n})
        said = Shown(changes._hidden(book)).parts
        assert (TEXTS.number("all.hidden", 1) in " ".join(said)) is (number == 1)
        assert bool(said) is (number == 1)
