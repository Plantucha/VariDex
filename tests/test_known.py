# SPDX-License-Identifier: Apache-2.0
"""PS1, PM5 and PM1. The record of the tested change is never evidence."""

from dataclasses import replace

import pytest

from varidex.rules import known, rulebook, scores
from varidex.rules import transcript as model
from varidex.rules.answer import Versions
from varidex.rules.known import Judged, Other
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
VERSIONS = Versions("2027-01-01", "gnomad 4.1", "revel 1.3")
CHANGED = Loss(model.MISSENSE, amino_acids=((9, "A", "G"),))
TESTED = Judged("chr1-5-A-G", "MADEUP1", frozenset({7}), (CHANGED,), 0.8, 0.0)
SURE, LIKELY = frozenset({"Pathogenic"}), frozenset({"Likely_pathogenic"})
SAME = Other("chr1-5-A-C", 8, SURE, 2, (CHANGED,), revel=0.8, spliceai=0.0)
STARTS = replace(TESTED, losses=(Loss(model.START_LOST),))
UNCLEAR = Loss(model.NOT_CLEAR, "why")


def amino(number: int, new: str) -> tuple[Loss, ...]:
    """Give a change of one amino acid."""
    return (Loss(model.MISSENSE, amino_acids=((number, "A", new),)),)


THIRD = replace(SAME, losses=amino(9, "V"))


def ps1(*others: Other, tested: Judged = TESTED) -> tuple[str, str | None]:
    """Give the state and the strength of PS1."""
    found = known.ps1(BOOK, tested, others, VERSIONS)
    return found.state, found.strength


def pm5(*others: Other, tested: Judged = TESTED) -> tuple[str, str | None]:
    """Give the state and the strength of PM5."""
    found = known.pm5(BOOK, tested, others, VERSIONS)
    return found.state, found.strength


NO = ("not_met", None)
CANNOT = ("cannot_tell", None)


def test_met() -> None:
    """The same amino acid is strong, a third one moderate. Likely is one lower."""
    both = SURE | LIKELY
    assert ps1(SAME) == ("met", "strong")
    assert pm5(THIRD) == ("met", "moderate")
    for classes in (LIKELY, both):
        assert ps1(replace(SAME, classes=classes)) == ("met", "moderate")
        assert pm5(replace(THIRD, classes=classes)) == ("met", "supporting")
    assert ps1(THIRD) == pm5(SAME) == ps1() == pm5() == NO


@pytest.mark.parametrize(
    "change",
    [
        # The tested change itself, by its letters or by its number at ClinVar.
        {"name": TESTED.name},
        {"record": 7},
        {"stars": 1},
        {"classes": frozenset({"Pathogenic", "Benign"})},
        {"classes": frozenset()},
        {"classes": frozenset({"Pathogenic,_low_penetrance"})},
        {"losses": amino(10, "G")},
        {"losses": amino(10, "V")},
        # The other change does harm through the cut of the RNA.
        {"spliceai": 0.21},
    ],
)
def test_no_evidence(change: dict[str, object]) -> None:
    """A record that is not another sure harmful change gives nothing."""
    assert ps1(replace(SAME, **change)) == NO  # type: ignore[arg-type]
    assert pm5(replace(THIRD, **change)) == NO  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kind", [model.STOP_GAINED, model.FRAMESHIFT, model.SYNONYMOUS, model.NOT_CLEAR]
)
def test_other_kind(kind: str) -> None:
    """A stop or a frameshift at the same place is not another amino acid."""
    row = replace(THIRD, losses=(Loss(kind, "why"),), revel=None)
    assert ps1(row) == pm5(row) == NO


def test_best_record() -> None:
    """The sure record counts, and not the first one."""
    likely = replace(SAME, record=1, classes=LIKELY, stars=4)
    for others in ((likely, SAME), (SAME, likely)):
        assert ps1(*others) == ("met", "strong")
        third = [replace(row, losses=THIRD.losses) for row in others]
        assert pm5(*third) == ("met", "moderate")


def test_cut_of_the_rna() -> None:
    """No rule holds when the tested change can cut the RNA at a new place."""
    assert ps1(SAME, tested=replace(TESTED, spliceai=0.2)) == ("met", "strong")
    assert ps1(SAME, tested=replace(TESTED, spliceai=0.21)) == NO
    assert pm5(THIRD, tested=replace(TESTED, spliceai=0.2)) == ("met", "moderate")
    assert pm5(THIRD, tested=replace(TESTED, spliceai=0.21)) == NO
    found = known.ps1(BOOK, replace(TESTED, spliceai=None), [SAME], VERSIONS)
    assert (found.state, found.evidence[1].value) == ("met", "None")


def test_revel() -> None:
    """The other change must not be worse. Without both scores nobody can say."""
    assert pm5(replace(THIRD, revel=0.81)) == NO
    assert pm5(replace(THIRD, revel=None)) == CANNOT
    assert pm5(THIRD, tested=replace(TESTED, revel=None)) == CANNOT
    # A worse one and one with no score: still no answer. A milder one decides.
    worse = replace(THIRD, revel=0.9)
    blind = replace(THIRD, record=9, revel=None)
    assert pm5(worse, blind) == CANNOT
    milder = replace(THIRD, record=10, classes=LIKELY, revel=0.5)
    assert pm5(worse, blind, milder) == ("met", "supporting")


def test_start() -> None:
    """Each other substitution that loses the start counts for PS1."""
    start = replace(SAME, losses=STARTS.losses)
    assert ps1(start, tested=STARTS) == ("met", "strong")
    assert ps1(replace(start, classes=LIKELY), tested=STARTS) == ("met", "moderate")
    assert ps1(SAME, tested=STARTS) == NO
    # A lost letter also loses the start, and it is no substitution.
    assert ps1(replace(start, name="chr1-5-AT-A"), tested=STARTS) == NO
    assert ps1(start, tested=replace(STARTS, name="chr1-5-AT-A")) == NO
    assert ps1(replace(start, record=7), tested=STARTS) == NO
    assert pm5(start, tested=STARTS) == NO


@pytest.mark.parametrize(
    ("losses", "others", "spot"),
    [
        ((CHANGED,), ("met", "strong"), "cannot_tell"),
        ((UNCLEAR,), CANNOT, "cannot_tell"),
        ((CHANGED, UNCLEAR), CANNOT, "cannot_tell"),
        ((Loss(model.IN_FRAME, length_change=1),), NO, "cannot_tell"),
        ((Loss(model.STOP_GAINED),), NO, "not_met"),
        ((Loss(model.SYNONYMOUS),), NO, "not_met"),
        ((), NO, "not_met"),
        ((replace(CHANGED, amino_acids=((9, "A", "G"), (10, "A", "V"))),), NO, None),
        ((CHANGED, replace(CHANGED, amino_acids=((8, "A", "G"),))), NO, None),
    ],
)
def test_kinds(
    losses: tuple[Loss, ...], others: tuple[str, str | None], spot: str | None
) -> None:
    """Only one amino acid that is another one can have a record like it."""
    tested = replace(TESTED, losses=losses)
    assert ps1(SAME, tested=tested) == others
    assert pm5(THIRD, tested=tested)[0] == others[0]
    if spot:
        assert known.pm1(tested).state == spot


def test_evidence() -> None:
    """The answer names the record, and what nobody looked at."""
    found = known.ps1(BOOK, TESTED, [SAME], VERSIONS)
    end = "classes=Pathogenic, stars=2, revel=0.8, spliceai=0.0"
    first, splice = found.evidence
    assert (first.source, first.version) == ("clinvar", "2027-01-01")
    assert first.value == f"record=8, change=A9G, {end}"
    assert (splice.source, splice.version) == ("spliceai", "gnomad 4.1")
    other = known.pm5(BOOK, TESTED, [THIRD], VERSIONS).evidence
    assert [(row.source, row.version) for row in other[1:]] == [
        ("revel", "revel 1.3"),
        ("spliceai", "gnomad 4.1"),
    ]
    start = replace(SAME, losses=STARTS.losses)
    lost = known.ps1(BOOK, STARTS, [start], VERSIONS).evidence[0]
    assert lost.value == f"record=8, change=chr1-5-A-C, {end}"
    assert found.not_checked == known.NOT_CHECKED
    assert known.pm5(BOOK, TESTED, [THIRD], VERSIONS).not_checked == known.NOT_CHECKED


def test_spot() -> None:
    """A cut protein has another reason than a silent change."""
    cut = replace(TESTED, losses=(Loss(model.SPLICE),))
    assert known.pm1(cut).reason == "not_for_a_cut_protein"


@pytest.mark.parametrize("gene", ["PKD1", "DSG2"])
def test_gene_with_a_weak_revel(gene: str) -> None:
    """PM5 compares no REVEL in a gene where REVEL works badly."""
    tested = replace(TESTED, gene=gene)
    found = known.pm5(BOOK, tested, [THIRD], VERSIONS)
    assert (found.state, found.reason) == ("cannot_tell", scores.WEAK)
    assert pm5(tested=tested) == NO
    assert ps1(SAME, tested=tested) == ("met", "strong")
