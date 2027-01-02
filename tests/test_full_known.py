# SPDX-License-Identifier: Apache-2.0
"""The complete answers of PS1, PM5 and PM1: each record of ClinVar as it stands."""

from dataclasses import replace

import pytest
from full_answer import full

from varidex.rules import known, rulebook
from varidex.rules import transcript as model
from varidex.rules.answer import Versions
from varidex.rules.known import Judged, Other
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
VERSIONS = Versions("2027-01-01", "gnomad 4.1", "1.3")
SURE, LIKELY = frozenset({"Pathogenic"}), frozenset({"Likely_pathogenic"})
G = Loss(model.MISSENSE, amino_acids=((5, "A", "G"),))
V = Loss(model.MISSENSE, amino_acids=((5, "A", "V"),))
FAR = Loss(model.MISSENSE, amino_acids=((6, "A", "V"),))
TWO = Loss(model.MISSENSE, amino_acids=((5, "A", "G"), (6, "A", "V")))
START = Loss(model.START_LOST)
SILENT = Loss(model.SYNONYMOUS)
UNCLEAR = Loss(model.NOT_CLEAR, "a_whole_exon")
TESTED = Judged("chr1-40-A-G", "G1", frozenset({7}), (G,), 0.8, 0.0)
SAME = Other("chr1-40-A-C", 8, SURE, 2, (G,), 0.7, 0.1)
THIRD = replace(SAME, losses=(V,))
SCORES = "\nrevel 1.3: 0.8\nspliceai gnomad 4.1: 0.0"
OPEN = "harmless_records_of_the_same_amino_acid"


def _row(change: str, record: int = 8, classes: str = "Pathogenic") -> str:
    return (
        f"\nclinvar 2027-01-01: record={record}, change={change}, classes={classes},"
        " stars=2, revel=0.7, spliceai=0.1"
    )


def _ps1(tested: Judged, *others: Other) -> str:
    return full(known.ps1(BOOK, tested, others, VERSIONS))


def _pm5(tested: Judged, *others: Other) -> str:
    return full(known.pm5(BOOK, tested, others, VERSIONS))


def test_a_record_without_one_amino_acid() -> None:
    """A record that changes no single amino acid stands with its letters."""
    row = replace(SAME, losses=(START,), classes=SURE | LIKELY)
    found = row.fact("2027-01-01")
    assert (found.source, found.version) == ("clinvar", "2027-01-01")
    assert found.value == (
        "record=8, change=chr1-40-A-C, classes=Likely_pathogenic/Pathogenic,"
        " stars=2, revel=0.7, spliceai=0.1"
    )


@pytest.mark.parametrize(
    ("loss", "answer"),
    [
        ((UNCLEAR,), "cannot_tell a_whole_exon -"),
        ((SILENT,), "not_met no_other_amino_acid -"),
        ((G, V), "not_met more_than_one_amino_acid -"),
        ((TWO,), "not_met more_than_one_amino_acid -"),
        ((G, replace(G, edge=2)), "not_met two_places_possible -"),
    ],
)
def test_not_one_amino_acid(loss: tuple[Loss, ...], answer: str) -> None:
    """PS1 and PM5 ask for one other amino acid."""
    tested = replace(TESTED, losses=loss)
    assert _ps1(tested, SAME) == f"PS1 {answer}"
    assert _pm5(tested, THIRD) == f"PM5 {answer}"


def test_ps1() -> None:
    """PS1 names its best record, and only this one."""
    nothing = "PS1 not_met no_other_harmful_change_like_it -"
    assert _ps1(TESTED, THIRD) == nothing
    splice = "\nspliceai gnomad 4.1: 0.0"
    strong = f"PS1 met same_amino_acid strong | {OPEN}{_row('A5G')}{splice}"
    weaker = replace(SAME, record=6, classes=LIKELY, stars=2)
    assert _ps1(TESTED, weaker, SAME) == _ps1(TESTED, SAME, weaker) == strong
    text = _row("A5G", 6, "Likely_pathogenic")
    assert (
        _ps1(TESTED, weaker)
        == f"PS1 met same_amino_acid moderate | {OPEN}{text}{splice}"
    )
    # Two records are equally good: the lower number stands there.
    later = replace(SAME, record=9)
    assert _ps1(TESTED, later, SAME) == _ps1(TESTED, SAME, later) == strong
    stars = replace(later, stars=3)
    assert "record=9" in _ps1(TESTED, SAME, stars)
    cut = replace(TESTED, spliceai=0.21)
    assert _ps1(cut, SAME) == (
        f"PS1 not_met the_rna_can_be_cut_wrongly -{_row('A5G')}"
        "\nspliceai gnomad 4.1: 0.21"
    )
    assert _ps1(replace(TESTED, spliceai=0.2), SAME).startswith("PS1 met")


def test_ps1_of_a_lost_start() -> None:
    """A lost start needs another substitution that loses it."""
    tested = replace(TESTED, losses=(START,))
    row = replace(SAME, losses=(START,))
    nothing = "PS1 not_met no_other_harmful_change_like_it -"
    assert _ps1(tested, row) == (
        f"PS1 met same_amino_acid strong | {OPEN}{_row('chr1-40-A-C')}"
        "\nspliceai gnomad 4.1: 0.0"
    )
    assert _ps1(tested, replace(row, name="chr1-40-AC-A")) == nothing
    assert _ps1(tested, SAME) == nothing
    longer = replace(tested, name="chr1-40-A-AC")
    assert _ps1(longer, row) == "PS1 not_met not_a_substitution -"


def test_pm5() -> None:
    """PM5 names the record that it compares, or each one when none helps."""
    nothing = "PM5 not_met no_other_harmful_change_at_the_place -"
    for row in (SAME, replace(SAME, losses=(FAR,)), replace(SAME, losses=(SILENT,))):
        assert _pm5(TESTED, row) == nothing
    reason = "another_amino_acid_at_the_place"
    strong = f"PM5 met {reason} moderate | {OPEN}{_row('A5V')}{SCORES}"
    likely = replace(THIRD, record=6, classes=LIKELY)
    # A record that says nothing about the place does not stop the search.
    assert _pm5(TESTED, SAME, likely, THIRD) == strong
    assert _pm5(TESTED, likely) == (
        f"PM5 met {reason} supporting | {OPEN}"
        f"{_row('A5V', 6, 'Likely_pathogenic')}{SCORES}"
    )
    later = replace(THIRD, record=9)
    assert _pm5(TESTED, later, THIRD) == strong
    assert "record=9" in _pm5(TESTED, THIRD, replace(later, stars=3))
    equal = replace(TESTED, revel=0.7)
    assert _pm5(equal, THIRD).startswith(f"PM5 met {reason} moderate")


def test_pm5_does_not_help() -> None:
    """PM5 names each record of the place when it gives no point."""
    later = replace(THIRD, record=9)
    both = _row("A5V") + _row("A5V", 9)
    low = "\nrevel 1.3: 0.69\nspliceai gnomad 4.1: 0.0"
    worse = _pm5(replace(TESTED, revel=0.69), THIRD, later)
    assert worse == f"PM5 not_met the_other_change_is_worse -{both}{low}"
    cut = _pm5(replace(TESTED, spliceai=0.21), THIRD, later)
    assert cut == (
        f"PM5 not_met the_rna_can_be_cut_wrongly -{both}"
        "\nrevel 1.3: 0.8\nspliceai gnomad 4.1: 0.21"
    )
    weak = _pm5(replace(TESTED, gene="DSG2"), THIRD, later)
    assert weak == f"PM5 cannot_tell revel_works_badly_in_this_gene -{both}{SCORES}"
    gone = "\nrevel 1.3: None\nspliceai gnomad 4.1: 0.0"
    none = _pm5(replace(TESTED, revel=None), THIRD)
    assert none == f"PM5 cannot_tell no_revel_to_compare -{_row('A5V')}{gone}"


def test_pm5_and_one_record_without_revel() -> None:
    """A record without REVEL is not worse, so the answer stays open."""
    empty = replace(THIRD, record=6, revel=None)
    low = replace(TESTED, revel=0.69)
    found = _pm5(low, empty, THIRD)
    assert found.startswith("PM5 cannot_tell no_revel_to_compare -\nclinvar")
    # The next record can still help.
    assert _pm5(TESTED, empty, THIRD).startswith("PM5 met")


@pytest.mark.parametrize(
    ("loss", "answer"),
    [
        (UNCLEAR, "cannot_tell a_whole_exon"),
        (START, "not_met not_for_a_cut_protein"),
        (SILENT, "not_met no_other_amino_acid"),
        (G, "cannot_tell no_list_of_hot_spots"),
        (Loss(model.IN_FRAME), "cannot_tell no_list_of_hot_spots"),
    ],
)
def test_pm1(loss: Loss, answer: str) -> None:
    """PM1 never gives a point."""
    assert full(known.pm1(replace(TESTED, losses=(loss,)))) == f"PM1 {answer} -"
