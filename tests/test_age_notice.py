# SPDX-License-Identifier: Apache-2.0
"""The notice before a result about a disease of adult life, or of an unknown age."""

import pytest

from varidex.rules.age_notice import Ages, Notice, notice, ways
from varidex.rules.disease import Link

DOMINANT, RECESSIVE = frozenset("D"), frozenset("R")
CHILD = frozenset({"Childhood"})
OWN = Ages("1", CHILD, DOMINANT)
OTHER = Ages("2", CHILD, DOMINANT)
SAME = {"MONDO:1": frozenset({"1"})}
OPEN = Notice(False, "before_adult_life")
RELATED = Notice(False, "before_adult_life", related=True)
NOT_KNOWN = Notice(True, "age_not_known")
ADULT = Notice(True, "adult_life_or_one_age_not_known")


def _link(disease: str = "MONDO:1", inheritance: str = "AD") -> Link:
    return Link(disease, inheritance, "Definitive")


def _ask(links: list[Link], *rows: Ages) -> Notice:
    return notice(links, rows, SAME)


def test_no_proven_disease() -> None:
    """A gene with no proven disease has no young disease, so the notice stays."""
    assert _ask([], OWN) == Notice(True, "no_proven_disease")


@pytest.mark.parametrize(
    ("ages", "expected"),
    [
        ({"Antenatal"}, OPEN),
        ({"Neonatal"}, OPEN),
        ({"Infancy"}, OPEN),
        ({"Childhood", "Adolescent"}, OPEN),
        ({"Antenatal", "Neonatal", "Infancy", "Childhood", "Adolescent"}, OPEN),
        ({"Adolescent"}, ADULT),
        ({"Childhood", "Adult"}, ADULT),
        ({"Childhood", "Elderly"}, ADULT),
        ({"Childhood", "All ages"}, ADULT),
        ({"All ages"}, ADULT),
        ({"Childhood", "a new word"}, ADULT),
        (set(), NOT_KNOWN),
    ],
)
def test_own_age(ages: set[str], expected: Notice) -> None:
    """Each age of the disease must be before adult life."""
    assert _ask([_link()], Ages("1", frozenset(ages), DOMINANT)) == expected


def test_own_age_before_a_related_one() -> None:
    """A disease with its own row does not read the row of another one."""
    adult = Ages("2", frozenset({"Adult"}), DOMINANT)
    assert _ask([_link()], adult, OWN) == OPEN
    assert _ask([_link()], Ages("1", frozenset(), DOMINANT), OTHER) == NOT_KNOWN


@pytest.mark.parametrize(
    ("inheritance", "lender", "expected"),
    [
        ("AD", DOMINANT, RELATED),
        ("AD", DOMINANT | RECESSIVE, RELATED),
        ("AD", RECESSIVE, NOT_KNOWN),
        ("SD", DOMINANT, NOT_KNOWN),
        ("SD", DOMINANT | RECESSIVE, RELATED),
        # A way that nobody knows is not the same as any other way.
        ("Unknown", DOMINANT, NOT_KNOWN),
        ("AD", frozenset(), NOT_KNOWN),
    ],
)
def test_related_age(
    inheritance: str, lender: frozenset[str], expected: Notice
) -> None:
    """A related disease lends its age only with the same inheritance."""
    row = Ages("2", CHILD, lender)
    assert _ask([_link("MONDO:2", inheritance)], row) == expected


def test_each_related_age_counts() -> None:
    """One related disease of adult life, or with no age, keeps the notice."""
    links = [_link("MONDO:2")]
    for ages in ({"Adult"}, set()):
        row = Ages("3", frozenset(ages), DOMINANT)
        assert _ask(links, OTHER, row) == _ask(links, row, OTHER) == ADULT


def test_one_disease_is_enough() -> None:
    """A gene with a young disease and another one keeps the notice."""
    other = _link("MONDO:2", "AR")
    assert _ask([_link(), other], OWN) == NOT_KNOWN
    assert _ask([other, _link()], OWN) == NOT_KNOWN
    young = Ages("2", CHILD, RECESSIVE)
    assert _ask([_link(), other], OWN, young) == RELATED
    assert _ask([other, _link()], OWN, young) == RELATED


def test_ways_of_one_disease_together() -> None:
    """Two links of one disease with two ways need a lender with both."""
    links = [_link("MONDO:2"), _link("MONDO:2", "AR")]
    assert _ask(links, OTHER) == NOT_KNOWN
    assert _ask(links, Ages("2", CHILD, DOMINANT | RECESSIVE)) == RELATED


def test_words_of_the_sources() -> None:
    """ClinGen, GenCC and Orphanet use other words for the same way."""
    for letter, words in {
        "R": ["AR", "Autosomal recessive"],
        "D": ["AD", "Autosomal dominant"],
        "X": ["XL", "X-linked", "X-linked recessive", "X-linked dominant"],
        "M": ["MT", "Mitochondrial", "Mitochondrial inheritance"],
        "Y": ["Y-linked", "Y-linked inheritance"],
    }.items():
        assert {ways([word]) for word in words} == {frozenset(letter)}
    for word in ("SD", "Semidominant", "Semi-dominant"):
        assert ways([word]) == {"D", "R"}
    assert ways(["Multigenic/multifactorial", ""]) == frozenset()
