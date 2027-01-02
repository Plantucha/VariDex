# SPDX-License-Identifier: Apache-2.0
"""The counts of harmful changes of a gene, without the record of the tested change."""

from dataclasses import replace

import pytest

from varidex.rules import gene_counts, reports, rulebook
from varidex.rules import transcript as model
from varidex.rules.known import Judged, Other
from varidex.rules.protein import KnownChanges
from varidex.rules.transcript import Loss, Transcript

BOOK = rulebook.load()
# The coding part has 10, 20 and 10 letters.
PLUS = Transcript("T1", True, ((1, 20), (31, 50), (61, 80)), 11, 70)
MINUS = replace(PLUS, plus=False)
SURE, LIKELY = frozenset({"Pathogenic"}), frozenset({"Likely_pathogenic"})
STOP = Loss(model.STOP_GAINED, decays=True)
OTHER = Loss(model.MISSENSE, amino_acids=((5, "A", "G"),))
TESTED = Judged("chr1-40-A-G", "G1", frozenset({7}), (STOP,), None, None)
ROW = Other("chr1-41-A-T", 8, SURE, 2, (STOP,), revel=None, spliceai=None)


def count(*rows: Other, tested: Judged = TESTED) -> KnownChanges:
    """Count the records for a change."""
    return gene_counts.known_changes(BOOK, "2027-01-01", PLUS, tested, rows)


@pytest.mark.parametrize(
    ("place", "plus", "minus"),
    [
        (10, None, None),
        (11, 1, 14),
        (13, 1, 13),
        (14, 2, 13),
        (20, 4, 11),
        (25, None, None),
        (31, 4, 10),
        (70, 14, 1),
        (71, None, None),
    ],
)
def test_amino_acid(place: int, plus: int | None, minus: int | None) -> None:
    """The number follows the gene across the introns, on both strands."""
    assert gene_counts.amino_acid(PLUS, place) == plus
    assert gene_counts.amino_acid(MINUS, place) == minus


def test_places() -> None:
    """The letter before a deletion is not touched. A place has a nearest exon."""
    assert gene_counts.first_place("chr1-40-A-G") == 40
    assert gene_counts.first_place("chr1-40-AC-A") == 41
    assert gene_counts.first_place("chr1-40-AC-GT") == 40
    assert gene_counts.first_place("chr1-40-ACG-TG") == 40
    for place, exon in ((1, 0), (22, 0), (25, 0), (26, 1), (50, 1), (59, 2), (80, 2)):
        assert gene_counts.nearest_exon(PLUS, place) == exon
    beside = replace(PLUS, exons=((1, 10), (11, 20)))
    assert gene_counts.nearest_exon(beside, 11) == 1


def test_null() -> None:
    """A null change counts when our model says that each RNA decays."""
    stays = Loss(model.STOP_GAINED, decays=False)
    far = replace(ROW, name="chr1-62-A-T")
    found = count(ROW, far)
    assert (found.null, found.all, found.exons, found.missense) == (2, 2, 2, 0)
    for losses in ((stays,), (STOP, stays), (replace(STOP, decays=None),), ()):
        found = count(replace(ROW, losses=losses))
        assert (found.null, found.all, found.exons) == (0, 1, 0)
    for classes in (LIKELY, SURE | LIKELY):
        found = count(replace(ROW, classes=classes))
        assert (found.null, found.all) == (0, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"name": TESTED.name},
        {"record": 7},
        {"stars": 1},
        {"classes": frozenset({"Pathogenic,_low_penetrance"})},
    ],
)
def test_own_record(change: dict[str, object]) -> None:
    """The record of the tested change leaves, and so does a weak one."""
    assert count(replace(ROW, **change)) == count()  # type: ignore[arg-type]


def test_facts_of_the_gene() -> None:
    """The counts name the date of ClinVar, and they say if the gene has one exon."""
    assert (count(ROW).version, count(ROW).one_exon) == ("2027-01-01", False)
    for exons, one in ((((1, 80),), True), (((1, 20), (31, 80)), False)):
        row = replace(PLUS, exons=exons)
        found = gene_counts.known_changes(BOOK, "2027-01-01", row, TESTED, [ROW])
        assert found.one_exon is one


def test_missense() -> None:
    """Another amino acid counts, but not one that can cut the RNA."""
    row = replace(ROW, losses=(OTHER,))
    assert (count(row).missense, count(row).all) == (1, 1)
    assert count(replace(row, losses=(OTHER, STOP))).missense == 0
    cuts = count(replace(row, spliceai=0.21))
    assert (cuts.missense, cuts.all) == (0, 1)


def test_before_the_next_start() -> None:
    """The start itself does not count: PS1 reads its records."""
    lost = replace(TESTED, losses=(Loss(model.START_LOST, next_start=4),))
    assert count(ROW).before_next_start is None

    def before(place: int, classes: frozenset[str] = SURE) -> int | None:
        row = replace(ROW, name=f"chr1-{place}-A-T", classes=classes)
        return count(row, tested=lost).before_next_start

    assert [before(place) for place in (11, 13, 14, 19, 20, 31)] == [0, 0, 1, 1, 0, 0]
    assert before(14, LIKELY) == 1
    assert before(25) == 0
    no_start = replace(TESTED, losses=(Loss(model.START_LOST),))
    row = replace(ROW, name="chr1-65-A-T")
    assert count(row, tested=no_start).before_next_start == 1
    # A record outside the coding part does not end the count, and each one adds to it.
    places = (25, 11, 14, 19, 65)
    rows = [replace(ROW, name=f"chr1-{place}-A-T") for place in places]
    assert count(*rows, tested=lost).before_next_start == 2


def test_in_the_exon() -> None:
    """For a splice site, the changes of the protein in the lost exon count."""
    site = replace(TESTED, name="chr1-51-G-A", losses=(Loss(model.SPLICE),))
    row = replace(ROW, losses=(OTHER,), classes=LIKELY)
    assert count(row).in_the_exon is None
    assert count(row, tested=site).in_the_exon == 1
    for change in (
        replace(row, name="chr1-62-A-T"),
        replace(row, losses=(STOP,)),
        replace(row, losses=()),
        replace(row, spliceai=0.21),
    ):
        assert count(change, tested=site).in_the_exon == 0


def test_classes_of_a_record() -> None:
    """One word against harm takes the whole record away."""
    assert reports.harmful_classes("Pathogenic/Likely_pathogenic") == SURE | LIKELY
    assert reports.harmful_classes("Pathogenic") == SURE
    assert reports.harmful_classes("") == frozenset()


@pytest.mark.parametrize("word", reports.CLASSES)
def test_each_class_of_harm(word: str) -> None:
    """ClinVar has four such classes. A low penetrance is a part of the name."""
    kinds = ("Pathogenic", "Likely_pathogenic")
    names = {f"{kind}{end}" for kind in kinds for end in ("", ",_low_penetrance")}
    assert word in names
    assert reports.harmful_classes(f"{word}|drug_response") == {word}
    assert len(names) == len(reports.CLASSES)


@pytest.mark.parametrize(
    "word",
    [
        "Benign",
        "Likely_benign",
        "Uncertain_significance",
        "Conflicting_classifications_of_pathogenicity",
    ],
)
def test_each_word_against_harm(word: str) -> None:
    """One such word is enough, also beside a class of harm."""
    assert reports.harmful_classes(f"{word}/Pathogenic") == frozenset()
