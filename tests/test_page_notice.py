# SPDX-License-Identifier: Apache-2.0
"""The view Start, the box that counts the hidden results, and the notice."""

import json
from dataclasses import replace

import pytest
from page_reader import Shown, only
from test_page_risks import Fixed, finding, finding_of

from varidex.page import notice, risks, start, texts, views
from varidex.page.book import Book
from varidex.page.results import Finding

TEXTS = texts.load()
SECRET = ("MADEUP3", "chrX")


class Hiding(Fixed):
    """Results that hide a number of entries."""

    def __init__(self, findings: int, more: int, *found: Finding) -> None:
        """Keep the numbers."""
        super().__init__(*found)
        self._hidden = {"findings": findings, "lines": findings + more}
        self.opened = False

    def hidden(self) -> dict[str, int]:
        """Give what stays hidden."""
        return self._hidden

    def read(self) -> int:
        """Give the number of all changes."""
        return 4_812_306


def hiding(book: Book, findings: int, more: int, *found: Finding) -> Book:
    """Put results into the run that hide some entries."""
    return replace(book, results=Hiding(findings, more, *found))


def test_no_view_tells_the_hidden_gene(book: Book) -> None:
    """Each view tells that the page hides one result, and never which one."""
    answer = views.Views(book)
    for name in set(views.VIEWS) - {"one"}:
        assert not [
            word for word in SECRET if word in json.dumps(answer({"view": name}))
        ]
    for name in ("start", "serious", "carrier"):
        assert only(Shown(answer({"view": name})["main"]).parts, "hide one result.")
    opened = answer({"view": "serious", "hidden": "show"})
    assert "MADEUP3" in opened["main"]
    assert only(Shown(opened["main"]).parts, "now show one result")
    assert "MADEUP3" in answer({"view": "start"})["main"]
    assert "MADEUP3" not in answer({"view": "start", "hidden": "hide"})["main"]


@pytest.mark.parametrize("choice", ["", "yes", True, 1, None, ["show"]])
def test_only_the_button_opens(book: Book, choice: object) -> None:
    """Another word, or the notice itself, opens nothing."""
    answer = views.Views(book)
    assert "MADEUP3" not in answer({"view": "serious", "hidden": choice})["main"]
    answer({"view": "notice", "back": "serious"})
    assert not book.results.opened


def test_switch(book: Book) -> None:
    """Off, the switch leads to the notice. On, it hides the results at once."""
    off = notice.box(book, "serious")
    assert 'data-view="notice" data-back="serious"' in off
    assert 'aria-pressed="false"' in off
    assert "data-hidden" not in off
    book.results.open(on=True)
    on = notice.box(book, "serious")
    assert 'data-view="serious" data-hidden="hide"' in on
    assert 'aria-pressed="true"' in on


@pytest.mark.parametrize(("back", "goes"), [("carrier", "carrier"), (None, "start")])
def test_notice(book: Book, back: object, goes: str) -> None:
    """Both buttons lead back to the view where the person came from."""
    made = notice.view(book, {"back": back})
    for choice in ("show", "hide"):
        assert f'data-view="{goes}" data-hidden="{choice}"' in made
    assert made.count('<button type="button"') == 2
    assert '<h1 tabindex="-1">' in made


@pytest.mark.parametrize(
    ("findings", "more", "said"),
    [
        (0, 0, []),
        (1, 0, ["hide one result.", "This result can tell"]),
        (2, 0, ["hide 2 results.", "These results can tell"]),
        (0, 1, ["hides one more line", "This result can tell"]),
        (1, 1, ["hide one result.", "hides one more line", "These results can tell"]),
        (0, 1200, ["hides 1,200 more lines", "These results can tell"]),
    ],
)
def test_numbers_of_the_box(
    book: Book, findings: int, more: int, said: list[str]
) -> None:
    """One result and more results each have words of their own."""
    made = hiding(book, findings, more)
    parts = Shown(notice.box(made, "start")).parts
    assert bool(parts) == bool(said)
    assert all(only(parts, words) for words in said)
    if said:
        plural = findings + more > 1
        shown = Shown(notice.view(made, {})).parts
        assert shown[0] == f"Before you see the hidden result{'s' * plural}"
        assert ("Show them" in shown) == ("Leave them hidden" in shown) == plural


def test_empty_list_beside_a_hidden_result(book: Book) -> None:
    """A page never says that nothing is there while it hides a result."""
    for name in ("serious.empty", "serious.first_none", "carrier.none", "start.none"):
        plain = notice.absent(hiding(book, 0, 3), name)
        assert plain == TEXTS(name)
        one = hiding(book, 1, 0)
        assert notice.absent(one, name).startswith("Apart from what these pages hide,")
        one.results.opened = True
        assert notice.absent(one, name) == plain


def test_start(book: Book) -> None:
    """Start counts the findings, shows them and has the pair on a line of its own."""
    parts = Shown(start.view(book, {})).parts
    assert parts[0] == "5 findings are worth confirming in a clinical lab"
    assert parts.count("MADEUP1") == 4
    assert parts.count("MADEUP2") == parts.count(TEXTS("start.pair")) == 1
    for name, number in book.results.counts().items():
        if name in ("judged", "uncertain"):
            assert parts[parts.index(TEXTS(f"start.facts.{name}")) - 1] == str(number)
    read = book.results.ask(
        "SELECT count(*) AS n FROM read_parquet($files)",
        files=book.results.files("read", "changes"),
    )
    assert parts[parts.index(TEXTS("start.facts.read")) - 1] == str(read[0]["n"])


def test_start_with_many_findings(book: Book) -> None:
    """Start shows the first five cards and names the number of all."""
    found = [finding("dominant") for _ in range(7)]
    parts = Shown(start.view(hiding(book, 0, 0, *found), {})).parts
    assert parts.count("ONE") == 5
    assert "Show all 7 serious findings" in parts
    assert "4,812,306" in parts


def test_start_without_a_finding(book: Book) -> None:
    """With no finding, Start says what this does not show."""
    found = [finding_of("carrier"), finding_of("carrier", gene_id="G2")]
    parts = Shown(start.view(hiding(book, 0, 0, *found), {})).parts
    assert parts[0] == TEXTS("start.none")
    assert TEXTS("serious.absent") in parts
    assert TEXTS("start.first") not in parts
    assert only(parts, "2 genes have one harmful copy")


def test_entries_with_few_stars(book: Book) -> None:
    """Start counts the harmful entries that are no finding."""
    results = Hiding(0, 0, finding("dominant"))
    made = replace(book, results=results)
    assert not only(Shown(start.view(made, {})).parts, "fewer than two stars")
    results.few = 37
    shown = Shown(start.view(made, {})).parts
    assert only(shown, "ClinVar calls 37 more changes harmful")
    assert shown[0].startswith("One finding is worth")


def test_start_with_hidden_results_only(book: Book) -> None:
    """The title of Start never says that a file with a hidden result has none."""
    parts = Shown(start.view(hiding(book, 1, 0), {})).parts
    assert parts[0] == TEXTS("start.none_hidden")
    assert TEXTS("start.no_carrier_hidden") in parts


def test_partner_of_a_hidden_change(book: Book) -> None:
    """A second gene can hide one of two harmful changes. Its partner stands alone here.

    So the page of the single copies says above the gene that it hides a result.
    """
    parts = Shown(risks.carrier(hiding(book, 1, 0, finding_of("carrier")), {})).parts
    (box,) = (x for x, part in enumerate(parts) if "hide one result." in part)
    assert box < parts.index("ONE")
    assert TEXTS("carrier.pairs") not in parts
