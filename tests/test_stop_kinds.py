# SPDX-License-Identifier: Apache-2.0
"""A change that loses or writes a stop: the length of the protein gives the kind."""

from dataclasses import replace

import pytest
from test_criteria import ABSENT, RECORDS, TESTED, by_rule, gene
from test_protein import pvs1
from test_transcript_edges import Gene

from varidex.rules import criteria, rulebook
from varidex.rules import transcript as model
from varidex.rules.criteria import Case
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
# Before the start, and the protein M E R H E L with its stop.
FRONT, CODING = "CCCCC", "ATG" + "GAACGCCATGAACTG" + "TAA"
# In the frame of the protein: A, a stop, R and a stop.
BACK = "GCATGACGTTGACC"
# The first letter of the amino acid L, and of the stop.
LAST, STOP = 20, 23
# A stop, and so many letters behind it that it can break the RNA down.
LONG = "TGA" + "GCA" * 20


def made_up(back: str = BACK, *more: str) -> Gene:
    """Give the gene with these letters and exons behind the stop."""
    first = FRONT + CODING
    return Gene(first + back, *more, start=len(FRONT), stop=len(first) - 1)


ONE_EXON = made_up()
# The usual stop stands near the last exon, and breaks nothing down.
NEAR = made_up(BACK, "CCCCC")
# The usual stop stands as far before the last exon as a new one.
FAR = made_up(BACK + "CGT" * 20, "CCCCC")


def sides(where: Gene, place: int, size: int, letters: str = "") -> list[list[Loss]]:
    """Replace letters of the gene. Give the answers of both strands."""
    first = where.at(place)
    return where.cut(first, first + size - 1, letters)


def seen(loss: Loss) -> tuple[object, ...]:
    """Give the parts that these tests compare."""
    share = None if loss.share is None else round(loss.share, 6)
    parts = (loss.kind, loss.reason, loss.length_change, loss.amino_acids)
    return (*parts, loss.moves, loss.decays, share)


def other(*amino_acids: tuple[int, str, str]) -> Loss:
    """Give the kind of a protein with other amino acids."""
    return Loss(model.MISSENSE, amino_acids=amino_acids)


SAME = Loss(model.SYNONYMOUS, moves=True)
UNKNOWN = Loss(model.NOT_CLEAR, "letter_that_is_not_known")
NO_LENGTH = ("not_met", "no_other_length_in_the_same_frame")
ONE_MORE = ("met", "one_amino_acid")
NOT_CUT, CUT = ("not_met", None), ("not_met", "not_a_silent_change")
MOVES = ("not_met", "silent_and_letters_came_or_went")
NO_ANSWER = ("cannot_tell", "letter_that_is_not_known")
SHORTER = Loss(model.STOP_GAINED, decays=False, share=1 / 6)
DECAYS = replace(SHORTER, decays=True)

# The gene, the place, the letters that go and come, the kind, PM4, PVS1 and BP7.
CASES = {
    "lost stop, same protein": (
        *(ONE_EXON, STOP, 6, "", SAME),
        *(NO_LENGTH, NOT_CUT, MOVES),
    ),
    "lost stop, same length": (
        *(ONE_EXON, LAST, 6, "", other((6, "L", "A"))),
        *(NO_LENGTH, NOT_CUT, CUT),
    ),
    "lost stop, shorter": (
        *(ONE_EXON, LAST - 3, 9, "", Loss(model.IN_FRAME, length_change=-1)),
        *(ONE_MORE, NOT_CUT, CUT),
    ),
    "lost stop, longer": (
        *(ONE_EXON, STOP, 1, "G", Loss(model.STOP_LOST, length_change=2)),
        *(("met", "stop_is_lost"), NOT_CUT, CUT),
    ),
    "new stop, same protein": (
        *(ONE_EXON, STOP, 0, "TGAGCA", SAME),
        *(NO_LENGTH, NOT_CUT, MOVES),
    ),
    "new stop, same length": (
        *(ONE_EXON, LAST, 0, "GCATAA", other((6, "L", "A"))),
        *(NO_LENGTH, NOT_CUT, CUT),
    ),
    "new stop, longer": (
        *(ONE_EXON, LAST, 0, "GCAGCATAA", Loss(model.IN_FRAME, length_change=1)),
        *(ONE_MORE, NOT_CUT, CUT),
    ),
    "new stop, shorter": (
        *(ONE_EXON, LAST, 0, "TAA", SHORTER),
        *(NO_LENGTH, ("met", "strong"), CUT),
    ),
    "letter that is not known": (
        *(ONE_EXON, LAST, 0, "GNATAA", UNKNOWN),
        *(NO_ANSWER, ("cannot_tell", None), NO_ANSWER),
    ),
    "same length, but the RNA breaks down": (
        *(NEAR, LAST, 0, "GCA" + LONG, DECAYS),
        *(NO_LENGTH, ("met", "very_strong"), CUT),
    ),
    "same protein, but the RNA breaks down": (
        *(NEAR, STOP, 0, LONG, replace(DECAYS, share=0.0)),
        *(NO_LENGTH, ("met", "very_strong"), CUT),
    ),
    "the usual stop stands as far from the end, same protein": (
        *(FAR, STOP, 0, LONG, SAME),
        *(NO_LENGTH, NOT_CUT, MOVES),
    ),
    "the usual stop stands as far from the end, shorter": (
        *(FAR, LAST, 0, "TAA", DECAYS),
        *(NO_LENGTH, ("met", "very_strong"), CUT),
    ),
}


@pytest.mark.parametrize(
    ("where", "place", "size", "letters", "loss", "pm4", "null", "bp7"),
    CASES.values(),
    ids=CASES,
)
def test_kind_and_rules(
    where: Gene,
    place: int,
    size: int,
    letters: str,
    loss: Loss,
    pm4: tuple[str, str],
    null: tuple[str, str | None],
    bp7: tuple[str, str],
) -> None:
    """Both strands give one kind, and the three rules read it."""
    for rows in sides(where, place, size, letters):
        assert {seen(row) for row in rows} == {seen(loss)}
        tested = replace(TESTED, losses=tuple(rows), revel=None)
        # PM4 asks for a conserved place, and BP7 for a place that is not.
        kept = criteria.answers(BOOK, Case(tested, ABSENT, 9.0, 9.0), gene())
        free = criteria.answers(BOOK, Case(tested, ABSENT, -9.0, -9.0), gene())
        assert by_rule(kept)["PM4"] == pm4
        assert by_rule(free)["BP7"] == bp7
        assert pvs1(*rows) == null


def test_equal_letters_keep_bp7() -> None:
    """A silent change that moves no letter still gets BP7."""
    rows, _ = sides(ONE_EXON, LAST + 2, 1, "A")
    assert rows == [Loss(model.SYNONYMOUS)]
    case = Case(replace(TESTED, losses=tuple(rows)), ABSENT, -9.0, -9.0)
    found = by_rule(criteria.answers(BOOK, case, gene()))
    assert found["BP7"] == ("met", "silent_and_not_conserved")


@pytest.mark.parametrize(
    ("rule", "answer"),
    [
        ("PS1", ("not_met", "more_than_one_amino_acid")),
        ("PM5", ("not_met", "more_than_one_amino_acid")),
        ("PP2", ("not_met", "more_than_one_amino_acid")),
        ("BP1", ("not_met", "more_than_one_amino_acid")),
        ("PP3", ("cannot_tell", "no_revel")),
        ("BP4", ("cannot_tell", "no_revel")),
    ],
)
def test_rules_for_one_amino_acid(rule: str, answer: tuple[str, str]) -> None:
    """Two new amino acids behind a lost stop get no point of these rules.

    REVEL holds a change of one letter only, thus it has no value here.
    """
    two = other((5, "E", "A"), (6, "L", "C"))
    where = made_up("GCATGCTGACC")
    for rows in sides(where, LAST - 3, 9):
        assert rows == [two]
        tested = replace(TESTED, losses=tuple(rows), revel=None)
        found = criteria.answers(BOOK, Case(tested, ABSENT), gene(*RECORDS))
        assert by_rule(found)[rule] == answer
