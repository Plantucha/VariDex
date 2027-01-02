# SPDX-License-Identifier: Apache-2.0
"""The complete answers of PP2, PP3, BP1, BP4 and BP7: each fact with its source."""

from collections.abc import Callable
from dataclasses import replace

import pytest
from full_answer import full

from varidex.rules import rulebook, scores
from varidex.rules import transcript as model
from varidex.rules.answer import Answer, Evidence, Versions
from varidex.rules.disease import Disease
from varidex.rules.protein import KnownChanges
from varidex.rules.rulebook import Rulebook
from varidex.rules.scores import Scores
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
SURE = Disease(True, frozenset({"dominant"}), sure=True)
NOBODY = Disease(False, frozenset())
MIDDLE = Scores(Versions("2027-01-01", "gnomad 4.1", "1.3"), "G1", 0.5, 0.15, 0.05)
LOW = replace(MIDDLE, revel=0.1, spliceai=0.01)
MISSENSE = Loss(model.MISSENSE, amino_acids=((5, "A", "G"),))
TWO = Loss(model.MISSENSE, amino_acids=((5, "A", "G"), (6, "A", "V")))
SILENT = Loss(model.SYNONYMOUS)
INTRON = Loss(model.INTRON, after_exon=7, before_exon=21)
UNCLEAR = Loss(model.NOT_CLEAR, "a_whole_exon")
SHORTER = Loss(model.IN_FRAME, length_change=-1)


def _facts(revel: float | None, spliceai: float | None) -> str:
    return f"\nrevel 1.3: {revel}\nspliceai gnomad 4.1: {spliceai}"


def _silent(spliceai: float | None, phylop: float | None) -> str:
    return f"\nspliceai gnomad 4.1: {spliceai}\nphylop gnomad 4.1: {phylop}"


Rule = Callable[[Rulebook, list[Loss], Scores], Answer]


@pytest.mark.parametrize(("rule", "name"), [(scores.pp3, "PP3"), (scores.bp4, "BP4")])
@pytest.mark.parametrize(
    ("loss", "change", "answer"),
    [
        (UNCLEAR, {}, "cannot_tell a_whole_exon -"),
        (Loss(model.STOP_GAINED), {}, "not_met pvs1_judges_this_change -"),
        (Loss(model.OUTSIDE), {}, "not_met outside_the_transcript -"),
        (
            MISSENSE,
            {"revel": None},
            f"cannot_tell no_revel -{_facts(None, 0.01)}",
        ),
        (
            MISSENSE,
            {"gene": "PKD1"},
            f"cannot_tell revel_works_badly_in_this_gene -{_facts(0.1, 0.01)}",
        ),
        (
            SHORTER,
            {},
            "cannot_tell no_score_for_this_kind -\nspliceai gnomad 4.1: 0.01",
        ),
        (
            SILENT,
            {"spliceai": None},
            "cannot_tell no_spliceai -\nspliceai gnomad 4.1: None",
        ),
    ],
)
def test_no_help_from_a_score(
    rule: Rule, name: str, loss: Loss, change: dict[str, object], answer: str
) -> None:
    """PP3 and BP4 give the same reason when no score helps."""
    found = rule(BOOK, [loss], replace(LOW, **change))  # type: ignore[arg-type]
    assert full(found) == f"{name} {answer}"


@pytest.mark.parametrize(
    ("loss", "revel", "spliceai", "answer"),
    [
        (
            MISSENSE,
            0.9,
            0.21,
            "met spliceai_is_high supporting\nspliceai gnomad 4.1: 0.21",
        ),
        (MISSENSE, 0.7, 0.2, f"met revel_is_high supporting{_facts(0.7, 0.2)}"),
        (MISSENSE, 0.69, 0.2, f"not_met revel_is_not_high -{_facts(0.69, 0.2)}"),
        (
            MISSENSE,
            0.69,
            None,
            f"not_met revel_is_not_high - | splicing{_facts(0.69, None)}",
        ),
        (
            SILENT,
            None,
            0.2,
            "not_met spliceai_is_not_high -\nspliceai gnomad 4.1: 0.2",
        ),
    ],
)
def test_pp3(loss: Loss, revel: float, spliceai: float, answer: str) -> None:
    """PP3 names the score that decides."""
    at = replace(MIDDLE, revel=revel, spliceai=spliceai)
    assert full(scores.pp3(BOOK, [loss], at)) == f"PP3 {answer}"


@pytest.mark.parametrize(
    ("loss", "revel", "spliceai", "answer"),
    [
        (
            MISSENSE,
            0.1,
            0.1,
            "not_met spliceai_is_not_low -\nspliceai gnomad 4.1: 0.1",
        ),
        (MISSENSE, 0.39, 0.09, f"met revel_is_low supporting{_facts(0.39, 0.09)}"),
        (MISSENSE, 0.4, 0.09, f"not_met revel_is_not_low -{_facts(0.4, 0.09)}"),
        (
            replace(MISSENSE, edge=4),
            0.1,
            None,
            f"met revel_is_low supporting | splicing{_facts(0.1, None)}",
        ),
        (
            replace(MISSENSE, edge=3),
            0.1,
            None,
            "cannot_tell no_spliceai_at_the_edge_of_an_exon -" + _facts(0.1, None),
        ),
        (
            replace(MISSENSE, edge=3),
            0.1,
            0.09,
            f"met revel_is_low supporting{_facts(0.1, 0.09)}",
        ),
        (
            SILENT,
            None,
            0.09,
            "met spliceai_is_low supporting\nspliceai gnomad 4.1: 0.09",
        ),
    ],
)
def test_bp4(loss: Loss, revel: float, spliceai: float, answer: str) -> None:
    """BP4 names the score that decides, and what nobody looked at."""
    at = replace(MIDDLE, revel=revel, spliceai=spliceai)
    assert full(scores.bp4(BOOK, [loss], at)) == f"BP4 {answer}"


MET = f"met silent_and_not_conserved supporting{_silent(0.01, 0.05)}"
NEAR = "not_met too_near_to_an_exon -"


@pytest.mark.parametrize(
    ("losses", "change", "answer"),
    [
        ([UNCLEAR], {}, "cannot_tell a_whole_exon -"),
        ([MISSENSE], {}, "not_met not_a_silent_change -"),
        ([SILENT], {}, MET),
        ([Loss(model.UTR)], {}, MET),
        ([INTRON], {}, MET),
        ([replace(INTRON, after_exon=6)], {}, NEAR),
        ([replace(INTRON, before_exon=20)], {}, NEAR),
        # Each way to write the change must be far enough.
        ([INTRON, replace(INTRON, before_exon=20)], {}, NEAR),
        (
            [SILENT],
            {"spliceai": 0.15},
            "not_met spliceai_is_not_low -\nspliceai gnomad 4.1: 0.15",
        ),
        (
            [SILENT],
            {"phylop": None},
            f"cannot_tell conservation_not_known -{_silent(0.01, None)}",
        ),
        ([SILENT], {"phylop": 0.1}, f"not_met conserved -{_silent(0.01, 0.1)}"),
    ],
)
def test_bp7(losses: list[Loss], change: dict[str, object], answer: str) -> None:
    """BP7 takes the answer of BP4 first, and then the conservation."""
    at = replace(LOW, **change)  # type: ignore[arg-type]
    assert full(scores.bp7(BOOK, losses, at)) == f"BP7 {answer}"


@pytest.mark.parametrize("gone", ["after_exon", "before_exon"])
def test_a_distance_is_absent(gone: str) -> None:
    """A change in an intron without a distance stops the run."""
    loss = replace(INTRON, **{gone: None})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=r"^a change in an intron has two distances$"):
        scores.bp7(BOOK, [loss], LOW)


def _known(null: int, missense: int, every: int) -> KnownChanges:
    return KnownChanges("2027-01-01", null, missense, every, 3)


def _clinvar(null: int, missense: int, every: int) -> str:
    return (
        f"\nclinvar_of_the_gene 2027-01-01: pathogenic: null={null},"
        f" missense={missense}, all={every}, exons=3;"
        " likely pathogenic too: before_next_start=None, in_the_exon=None"
    )


Z = Evidence("gnomad_constraint", "4.1.1", "3.09")
Z_TEXT = "\ngnomad_constraint 4.1.1: 3.09"


@pytest.mark.parametrize(
    ("loss", "disease", "known", "constraint", "answer"),
    [
        (UNCLEAR, SURE, (0, 3, 9), Z, "cannot_tell a_whole_exon -"),
        (SILENT, SURE, (0, 3, 9), Z, "not_met no_other_amino_acid -"),
        (TWO, SURE, (0, 3, 9), Z, "not_met more_than_one_amino_acid -"),
        (MISSENSE, SURE, (0, 3, 9), None, "cannot_tell no_missense_z -"),
        (
            MISSENSE,
            SURE,
            (0, 3, 9),
            replace(Z, value="3.08"),
            "not_met gene_permits_missense -\ngnomad_constraint 4.1.1: 3.08"
            + _clinvar(0, 3, 9),
        ),
        (
            MISSENSE,
            NOBODY,
            (0, 3, 9),
            Z,
            "cannot_tell no_proven_link_with_a_disease -",
        ),
        (
            MISSENSE,
            SURE,
            (0, 2, 9),
            Z,
            f"cannot_tell missense_as_a_cause_not_known -{Z_TEXT}{_clinvar(0, 2, 9)}",
        ),
        (
            MISSENSE,
            SURE,
            (0, 3, 30),
            Z,
            f"not_met missense_is_a_rare_cause -{Z_TEXT}{_clinvar(0, 3, 30)}",
        ),
        (
            MISSENSE,
            SURE,
            (0, 3, 29),
            Z,
            (
                "met missense_is_a_common_cause supporting | constraint_of_the_region"
                f"{Z_TEXT}{_clinvar(0, 3, 29)}"
            ),
        ),
    ],
)
def test_pp2(
    loss: Loss,
    disease: Disease,
    known: tuple[int, int, int],
    constraint: Evidence | None,
    answer: str,
) -> None:
    """PP2 names the Z score of the gene and its harmful changes."""
    found = scores.pp2(BOOK, [loss], disease, _known(*known), constraint)
    assert full(found) == f"PP2 {answer}"


def test_pp2_with_two_places() -> None:
    """A change with two places that give one and the same amino acid keeps PP2."""
    rows = [MISSENSE, replace(MISSENSE, edge=2)]
    found = scores.pp2(BOOK, rows, SURE, _known(0, 3, 9), Z)
    assert (found.state, found.reason) == ("met", "missense_is_a_common_cause")


@pytest.mark.parametrize(
    ("loss", "disease", "known", "places", "answer"),
    [
        (UNCLEAR, SURE, (9, 1, 10), (0.01, 0.05), "cannot_tell a_whole_exon -"),
        (SILENT, SURE, (9, 1, 10), (0.01, 0.05), "not_met no_other_amino_acid -"),
        (TWO, SURE, (9, 1, 10), (0.01, 0.05), "not_met more_than_one_amino_acid -"),
        (
            MISSENSE,
            NOBODY,
            (9, 1, 10),
            (0.01, 0.05),
            "cannot_tell no_proven_link_with_a_disease -",
        ),
        (
            MISSENSE,
            SURE,
            (9, 0, 9),
            (0.01, 0.05),
            "cannot_tell too_few_harmful_changes",
        ),
        (
            MISSENSE,
            SURE,
            (17, 2, 19),
            (0.01, 0.05),
            "not_met cut_is_not_the_main_cause",
        ),
        (MISSENSE, SURE, (9, 1, 10), (0.01, 0.1), "not_met conserved"),
        (MISSENSE, SURE, (9, 1, 10), (None, 0.1), "not_met conserved"),
        (MISSENSE, SURE, (9, 1, 10), (0.1, 0.05), "not_met spliceai_is_not_low"),
        (MISSENSE, SURE, (9, 1, 10), (0.1, None), "not_met spliceai_is_not_low"),
        (MISSENSE, SURE, (9, 1, 10), (None, 0.05), "cannot_tell a_score_is_absent"),
        (MISSENSE, SURE, (9, 1, 10), (0.01, None), "cannot_tell a_score_is_absent"),
        (MISSENSE, SURE, (9, 1, 10), (0.01, 0.05), "met cut_is_the_main_cause"),
    ],
)
def test_bp1(
    loss: Loss,
    disease: Disease,
    known: tuple[int, int, int],
    places: tuple[float | None, float | None],
    answer: str,
) -> None:
    """BP1 names the harmful changes of the gene and the two scores."""
    spliceai, phylop = places
    at = replace(MIDDLE, spliceai=spliceai, phylop=phylop)
    found = scores.bp1(BOOK, [loss], disease, _known(*known), at)
    if not answer.endswith(" -"):
        met = answer.startswith("met")
        answer += " supporting | conservation_of_the_region" if met else " -"
        answer += f"{_clinvar(*known)}\nphylop gnomad 4.1: {phylop}"
        answer += f"\nspliceai gnomad 4.1: {spliceai}"
    assert full(found) == f"BP1 {answer}"
