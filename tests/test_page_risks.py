# SPDX-License-Identifier: Apache-2.0
"""The cards, and the views Serious inherited risks and Carrier status."""

from dataclasses import replace
from typing import Any

import pytest
from page_reader import Shown, only

from varidex.annotate_sql import SEVERITY
from varidex.page import cards, risks, texts
from varidex.page.book import Book
from varidex.page.results import Finding, Gene, Results
from varidex.rules.age_notice import Notice
from varidex.rules.disease import Link

TEXTS = texts.load()
YOUNG = Notice(False, "begins_early")
ROW: dict[str, Any] = {
    "id": 1,
    "change": "chr1-5-A-C",
    "gene": "ONE",
    "gene_id": "G1",
    "hgvsc": "T1:c.5A>C",
    "effect": "missense_variant",
    "class": "uncertain",
    "reason": "points",
    "points": 1,
    "file": "clear",
    "clinvar": "Pathogenic/Likely_pathogenic|risk_factor",
    "side": "harmful",
    "stars": 2,
    "evidence": "moderate",
    "differs": True,
}


def link(name: str) -> Link:
    """Make a proven link of the gene to one disease."""
    return Link(f"MONDO:{name}", "AD", "Definitive", name, "made")


def finding(
    *modes: str, copies: str = "one", names: str = "abc", **row: object
) -> Finding:
    """Make a finding with the facts that a test needs."""
    links = tuple(link(name) for name in names)
    gene = Gene(links, frozenset(modes), YOUNG)
    return Finding({**ROW, **row}, gene, copies, "serious", False)


def test_pairs_of_two_genes() -> None:
    """Each gene has one pair, also when the changes of two genes stand mixed."""
    found = [
        replace(finding(id=number, gene=gene), place=place)
        for number, gene, place in (
            (4, "TWO", "pair"),
            (1, "ONE", "pair"),
            (2, "TWO", "pair"),
            (3, "ONE", "pair"),
            (5, "ONE", "carrier"),
        )
    ]
    made = [[one.row["id"] for one in pair] for pair in risks.pairs(found)]
    assert made == [[1, 3], [2, 4]]


class Fixed(Results):
    """Results with the findings that a test gives. None stays hidden."""

    few = 0
    opened = False

    def __init__(self, *found: Finding) -> None:
        """Keep the findings and open no file."""
        self._found = list(found)

    def findings(self) -> list[Finding]:
        """Give the findings."""
        return self._found

    def hidden(self) -> dict[str, int]:
        """Give what stays hidden."""
        return {"findings": 0, "lines": 0}

    def counts(self) -> dict[str, int]:
        """Give a count of the uncertain changes."""
        return {"uncertain": 19046, "few_stars": self.few, "judged": 21704}


def with_findings(book: Book, *found: Finding) -> Book:
    """Put other findings into the run."""
    return replace(book, results=Fixed(*found))


def test_each_effect_has_a_text() -> None:
    """The page knows each effect that the second step can write."""
    assert len(SEVERITY) > 30
    for term in SEVERITY:
        short, sentence = TEXTS.row(f"effect.{term}")
        assert short
        assert sentence.endswith(".")


def test_serious(book: Book) -> None:
    """The four harmful changes of the made-up gene have a card each."""
    parts = Shown(risks.serious(book, {})).parts
    assert parts.count("MADEUP1") == parts.count("differs") == 4
    assert not {"MADEUP2", "MADEUP3"} & set(parts)
    assert TEXTS("serious.unproven") not in parts
    assert TEXTS("serious.first_none_hidden") in parts
    assert only(parts, "The file shows this change poorly.")
    # Each card says it, and so does the note at the end.
    assert only(parts, "“Uncertain” does not mean “harmless”.", 5)


def test_serious_without_a_finding(book: Book) -> None:
    """An empty list says what it does not show."""
    shown = Shown(risks.serious(with_findings(book, finding_of("pair")), {})).parts
    assert TEXTS("serious.empty") in shown
    assert TEXTS("serious.absent") in shown
    assert only(shown, "19,046 changes are uncertain.")


def finding_of(place: str, **row: object) -> Finding:
    """Make a finding of one page."""
    made = finding("recessive")
    return replace(made, place=place, row={**made.row, **row})


def test_order_of_the_parts(book: Book) -> None:
    """A gene of the list stands first, and a gene with no proven link stands last."""
    found = [
        finding(names="", gene="LAST"),
        finding("dominant", gene="NEXT"),
        replace(finding(names="", gene="FIRST"), first=True),
        replace(finding("dominant", gene="ALSO"), first=True),
    ]
    parts = Shown(risks.serious(with_findings(book, *found), {})).parts
    order = ("serious.first", "FIRST", "serious.other", "NEXT", "serious.unproven")
    at = [parts.index(TEXTS(x) if "." in x else x) for x in (*order, "LAST")]
    assert at == sorted(at)
    assert [parts.count(name) for name in ("FIRST", "ALSO", "NEXT")] == [1, 1, 1]
    assert parts.count("LAST") == 1
    assert TEXTS("serious.first_none") not in parts


@pytest.mark.parametrize(
    ("modes", "copies", "said"),
    [
        ("dominant", "one", ""),
        ("recessive", "both", "the disease itself is possible"),
        ("recessive", "each", "the disease itself is possible"),
        ("recessive", "unknown", "the number of copies matters"),
        ("x_linked", "one", "we do not know if it causes the disease"),
        ("x_linked", "only", "no second copy can help"),
        ("semidominant", "one", "it is usually worse"),
        ("dominant recessive", "one", "Another one needs two"),
        ("dominant semidominant", "one", ""),
        ("dominant unknown", "one", "We do not know how many harmful copies"),
    ],
)
def test_meaning_of_the_copies(modes: str, copies: str, said: str) -> None:
    """The way of inheritance and the copies together say what one result means."""
    made = cards.meaning(finding(*modes.split(), copies=copies), TEXTS)
    assert said in made
    assert bool(said) == bool(made)


def test_card(book: Book) -> None:
    """A card shows both classes in their own words, and what the file shows."""
    shown = finding("dominant", names="abcd")
    parts = Shown(cards.finding(book, shown, "start")).parts
    assert parts[:3] == ["ONE", "a, b, and 2 more", "c.5A>C"]
    assert "Pathogenic/Likely pathogenic, risk factor" in parts
    assert only(parts, "2 of 4 stars, ClinVar of ")
    assert f"1 point, {book.run.rules}" in parts
    assert only(parts, "This file shows the change on one copy.")
    assert len(book.run.rules) < 40


def test_card_of_a_change_with_no_class(book: Book) -> None:
    """A change that the rules cannot judge says why, and gets no points."""
    bare = finding(
        names="",
        gene=None,
        hgvsc=None,
        effect=None,
        clinvar=None,
        stars=None,
        differs=False,
        points=None,
        reason="outside_each_gene",
    )
    bare = replace(bare, row={**bare.row, "class": "no_class"})
    related = replace(bare, gene=Gene((), frozenset(), replace(YOUNG, related=True)))
    parts = Shown(cards.finding(book, related, "start")).parts
    assert parts[:3] == ["no gene", "no proven link to a disease", "chr1-5-A-C"]
    assert parts[3] == TEXTS("card.related")
    assert {"No entry", "No class", "outside each gene"} <= set(parts)
    assert not [part for part in parts if "star" in part or "point" in part]
    assert only(parts, "does not mean", 0)


def test_laboratories_disagree() -> None:
    """A conflict at ClinVar has one short word, and points have a real minus."""
    assert cards.clinvar_word({**ROW, "side": "disagree"}, TEXTS).endswith("disagree")
    assert cards.points(-4) == "\N{MINUS SIGN}4"


def test_carrier(book: Book) -> None:
    """Two changes in one gene stand in one card, and the page cannot tell more."""
    parts = Shown(risks.carrier(book, {})).parts
    assert parts.count("MADEUP2") == 1
    assert {"c.46C>T", "c.90+1G>A", TEXTS("carrier.pair_head")} <= set(parts)
    assert TEXTS("carrier.none_hidden") in parts
    assert "MADEUP1" not in parts


def test_one_harmful_copy(book: Book) -> None:
    """A gene with one harmful copy has a row, and without an entry it has no stars."""
    found = [
        finding_of("carrier"),
        finding_of("carrier", gene="BARE", clinvar=None, stars=None),
        finding("dominant", gene="OTHER"),
    ]
    parts = Shown(risks.carrier(with_findings(book, *found), {})).parts
    assert parts.index("BARE") < parts.index("ONE")
    assert "OTHER" not in parts
    assert parts.count("2 of 4 stars") == 1
    assert TEXTS("carrier.pairs") not in parts
    assert TEXTS("carrier.none") not in parts
