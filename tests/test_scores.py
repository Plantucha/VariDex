# SPDX-License-Identifier: Apache-2.0
"""The rules that read a score: each edge, and each score that is absent."""

from dataclasses import replace

import pytest

from varidex.rules import rulebook, scores
from varidex.rules import transcript as model
from varidex.rules.answer import Answer, Evidence, Versions
from varidex.rules.disease import Disease
from varidex.rules.protein import KnownChanges
from varidex.rules.scores import Scores
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
PROVEN = Disease(True, frozenset({"dominant"}), sure=True)
NO_LINK = Disease(False, frozenset())
MISSENSE = Loss(model.MISSENSE, amino_acids=((2, "A", "G"),))
SILENT = Loss(model.SYNONYMOUS)
UTR = Loss(model.UTR)
DEEP = Loss(model.INTRON, after_exon=7, before_exon=21)
IN_FRAME = Loss(model.IN_FRAME, length_change=-1)
LONGER = Loss(model.STOP_LOST, length_change=2)
UNCLEAR = Loss(model.NOT_CLEAR, "a_whole_exon")
NULL = [model.STOP_GAINED, model.FRAMESHIFT, model.SPLICE, model.START_LOST]
TABLES = "made-up 1"
VERSIONS = Versions("clinvar 1", "gnomad 2", "revel 3")
MET, NOT_MET, CANNOT_TELL = "met", "not_met", "cannot_tell"


def table(
    revel: float | None = None,
    spliceai: float | None = None,
    phylop: float | None = None,
) -> Scores:
    """Give the scores of a made-up change."""
    return Scores(VERSIONS, "MADEUP1", revel, spliceai, phylop)


@pytest.mark.parametrize(
    ("revel", "spliceai", "harmful", "harmless"),
    [
        (0.7, 0.0, MET, NOT_MET),
        (0.699, 0.0, NOT_MET, NOT_MET),
        (0.4, 0.0, NOT_MET, NOT_MET),
        (0.399, 0.0, NOT_MET, MET),
        # REVEL judges the amino acid. SpliceAI adds to it, and can be absent.
        (0.9, None, MET, NOT_MET),
        (0.1, None, NOT_MET, MET),
        # SpliceAI alone is enough for PP3, and it stops BP4.
        (None, 0.21, MET, NOT_MET),
        (0.1, 0.21, MET, NOT_MET),
        (0.1, 0.2, NOT_MET, NOT_MET),
        (0.1, 0.1, NOT_MET, NOT_MET),
        (0.1, 0.099, NOT_MET, MET),
        (None, 0.0, CANNOT_TELL, CANNOT_TELL),
        (None, None, CANNOT_TELL, CANNOT_TELL),
    ],
)
def test_other_amino_acid(
    revel: float | None, spliceai: float | None, harmful: str, harmless: str
) -> None:
    """REVEL and SpliceAI of another amino acid, at each edge."""
    row = table(revel, spliceai)
    assert scores.pp3(BOOK, [MISSENSE], row).state == harmful
    assert scores.bp4(BOOK, [MISSENSE], row).state == harmless


@pytest.mark.parametrize("loss", [SILENT, UTR, DEEP])
@pytest.mark.parametrize(
    ("spliceai", "harmful", "harmless"),
    [
        (0.21, MET, NOT_MET),
        (0.2, NOT_MET, NOT_MET),
        (0.1, NOT_MET, NOT_MET),
        (0.099, NOT_MET, MET),
        (None, CANNOT_TELL, CANNOT_TELL),
    ],
)
def test_silent(
    loss: Loss, spliceai: float | None, harmful: str, harmless: str
) -> None:
    """Only SpliceAI judges a silent change. A REVEL beside it does not count."""
    row = table(0.9, spliceai)
    assert scores.pp3(BOOK, [loss], row).state == harmful
    row = table(0.1, spliceai)
    assert scores.bp4(BOOK, [loss], row).state == harmless


@pytest.mark.parametrize("loss", [IN_FRAME, LONGER])
def test_other_length(loss: Loss) -> None:
    """No score judges another length. Only a new cut of the RNA counts."""
    for spliceai in (None, 0.0):
        row = table(0.9, spliceai)
        assert scores.pp3(BOOK, [loss], row).reason == "no_score_for_this_kind"
        row = table(0.1, spliceai)
        assert scores.bp4(BOOK, [loss], row).reason == "no_score_for_this_kind"
    assert scores.pp3(BOOK, [loss], table(None, 0.3)).state == MET
    assert scores.bp4(BOOK, [loss], table(None, 0.3)).state == NOT_MET


def judge(losses: list[Loss], row: Scores) -> list[Answer]:
    """Ask each of the three rules that read scores only."""
    return [rule(BOOK, losses, row) for rule in (scores.pp3, scores.bp4, scores.bp7)]


@pytest.mark.parametrize("kind", [*NULL, model.OUTSIDE])
def test_not_judged(kind: str) -> None:
    """PVS1 judges a cut protein. A change outside the transcript gets no rule."""
    for row in (table(0.9, 0.9, 0.0), table(0.0, 0.0, 0.0)):
        assert {found.state for found in judge([Loss(kind)], row)} == {NOT_MET}
        assert {found.state for found in judge([], row)} == {NOT_MET}


def test_two_places() -> None:
    """A change with two effects, or with one that is not clear, has no answer."""
    for losses in ([SILENT, UTR], [SILENT, UNCLEAR], [UNCLEAR]):
        for row in (table(0.9, 0.9, 0.0), table(0.0, 0.0, 0.0)):
            assert {found.state for found in judge(losses, row)} == {CANNOT_TELL}
    assert judge([SILENT, UNCLEAR], table())[0].reason == "a_whole_exon"
    assert judge([SILENT, UTR], table())[0].reason == "two_effects_possible"


@pytest.mark.parametrize(
    ("loss", "spliceai", "phylop", "state"),
    [
        (SILENT, 0.0, 0.099, MET),
        (UTR, 0.0, 0.099, MET),
        (DEEP, 0.0, 0.099, MET),
        (SILENT, 0.0, 0.1, NOT_MET),
        (SILENT, 0.0, None, CANNOT_TELL),
        (SILENT, 0.1, 0.0, NOT_MET),
        (SILENT, None, 0.0, CANNOT_TELL),
        (MISSENSE, 0.0, 0.0, NOT_MET),
        (IN_FRAME, 0.0, 0.0, NOT_MET),
        (replace(DEEP, after_exon=6), 0.0, 0.0, NOT_MET),
        (replace(DEEP, before_exon=20), 0.0, 0.0, NOT_MET),
    ],
)
def test_bp7(
    loss: Loss, spliceai: float | None, phylop: float | None, state: str
) -> None:
    """A silent change with BP4, far from an exon, at a place that is not conserved."""
    assert scores.bp7(BOOK, [loss], table(0.1, spliceai, phylop)).state == state


def test_bp7_each_place() -> None:
    """A deletion in an intron must be far from the exon at each of its places."""
    near = replace(DEEP, after_exon=6, before_exon=22)
    assert scores.bp7(BOOK, [DEEP, near], table(None, 0.0, 0.0)).state == NOT_MET
    with pytest.raises(ValueError, match="two distances"):
        scores.bp7(BOOK, [Loss(model.INTRON)], table(None, 0.0, 0.0))


def known(null: int, missense: int, total: int) -> KnownChanges:
    """Give the harmful changes of a made-up gene."""
    return KnownChanges(TABLES, null, missense, total, exons=4)


def constraint(value: float) -> Evidence:
    """Give the missense Z score of a made-up gene."""
    return Evidence("gnomad_constraint", TABLES, str(value))


@pytest.mark.parametrize(
    ("loss", "disease", "changes", "score", "state"),
    [
        (MISSENSE, PROVEN, known(0, 3, 29), 3.09, MET),
        (MISSENSE, PROVEN, known(0, 3, 30), 3.09, NOT_MET),
        (MISSENSE, PROVEN, known(0, 2, 2), 3.09, CANNOT_TELL),
        (MISSENSE, PROVEN, known(0, 0, 0), 3.09, CANNOT_TELL),
        (MISSENSE, PROVEN, known(0, 3, 3), 3.08, NOT_MET),
        (MISSENSE, PROVEN, known(0, 3, 3), None, CANNOT_TELL),
        (MISSENSE, NO_LINK, known(0, 3, 3), 3.09, CANNOT_TELL),
        (SILENT, PROVEN, known(0, 3, 3), 3.09, NOT_MET),
        (UNCLEAR, PROVEN, known(0, 3, 3), 3.09, CANNOT_TELL),
    ],
)
def test_pp2(
    loss: Loss,
    disease: Disease,
    changes: KnownChanges,
    score: float | None,
    state: str,
) -> None:
    """Few changes in people, and harmful ones are known."""
    fact = None if score is None else constraint(score)
    assert scores.pp2(BOOK, [loss], disease, changes, fact).state == state


QUIET = table(0.5, 0.0, 0.0)


@pytest.mark.parametrize(
    ("loss", "disease", "changes", "row", "state"),
    [
        (MISSENSE, PROVEN, known(9, 1, 10), QUIET, MET),
        (MISSENSE, PROVEN, known(8, 1, 9), QUIET, CANNOT_TELL),
        (MISSENSE, PROVEN, known(0, 0, 0), QUIET, CANNOT_TELL),
        (MISSENSE, PROVEN, known(89, 1, 100), QUIET, NOT_MET),
        (MISSENSE, NO_LINK, known(9, 1, 10), QUIET, CANNOT_TELL),
        (MISSENSE, PROVEN, known(9, 1, 10), replace(QUIET, phylop=0.1), NOT_MET),
        (MISSENSE, PROVEN, known(9, 1, 10), replace(QUIET, phylop=None), CANNOT_TELL),
        (MISSENSE, PROVEN, known(9, 1, 10), replace(QUIET, spliceai=0.1), NOT_MET),
        (MISSENSE, PROVEN, known(9, 1, 10), table(0.5, None, 0.0), CANNOT_TELL),
        (MISSENSE, PROVEN, known(9, 1, 10), table(0.5, None, 0.1), NOT_MET),
        (SILENT, PROVEN, known(9, 1, 10), QUIET, NOT_MET),
        (UNCLEAR, PROVEN, known(9, 1, 10), QUIET, CANNOT_TELL),
    ],
)
def test_bp1(
    loss: Loss, disease: Disease, changes: KnownChanges, row: Scores, state: str
) -> None:
    """Nearly each harmful change cuts the protein, and the place is not conserved."""
    assert scores.bp1(BOOK, [loss], disease, changes, row).state == state


def test_never_both() -> None:
    """PP2 and BP1 speak against each other, so no gene can have both."""
    for total in range(1, 60):
        for missense in range(total + 1):
            changes = known(total - missense, missense, total)
            harm = scores.pp2(BOOK, [MISSENSE], PROVEN, changes, constraint(5.0))
            none = scores.bp1(BOOK, [MISSENSE], PROVEN, changes, QUIET)
            assert MET not in {harm.state} & {none.state}


def test_evidence() -> None:
    """An answer shows its scores, and also the one that is absent."""
    changes, fact = known(0, 9, 9), constraint(4.0)
    answer = scores.pp2(BOOK, [MISSENSE], PROVEN, changes, fact)
    assert answer.not_checked == ("constraint_of_the_region",)
    answer = scores.bp1(BOOK, [MISSENSE], PROVEN, known(10, 0, 10), QUIET)
    assert answer.not_checked == ("conservation_of_the_region",)
    answer = scores.bp4(BOOK, [MISSENSE], table(0.1))
    found = [(fact.source, fact.version, fact.value) for fact in answer.evidence]
    assert found == [("revel", "revel 3", "0.1"), ("spliceai", "gnomad 2", "None")]
    answer = scores.pp3(BOOK, [MISSENSE], table(0.1, 0.5))
    assert [fact.source for fact in answer.evidence] == ["spliceai"]


@pytest.mark.parametrize(
    ("edge", "spliceai", "state"),
    [
        (1, None, CANNOT_TELL),
        (3, None, CANNOT_TELL),
        (4, None, MET),
        (None, None, MET),
        (1, 0.0, MET),
        (1, 0.1, NOT_MET),
    ],
)
def test_edge_of_an_exon(edge: int | None, spliceai: float | None, state: str) -> None:
    """Beside an intron, a low REVEL alone does not say that a change is harmless."""
    row = replace(MISSENSE, edge=edge)
    assert scores.bp4(BOOK, [row], table(0.1, spliceai)).state == state
    # A high REVEL stays no evidence for harmless, with or without SpliceAI.
    assert scores.bp4(BOOK, [row], table(0.9, spliceai)).state == NOT_MET


def test_splicing_is_open() -> None:
    """When REVEL answers alone, the answer says that nobody looked at the cut."""
    for rule, revel in ((scores.bp4, 0.1), (scores.pp3, 0.1)):
        assert rule(BOOK, [MISSENSE], table(revel)).not_checked == ("splicing",)
        assert rule(BOOK, [MISSENSE], table(revel, 0.0)).not_checked == ()


@pytest.mark.parametrize("gene", ["PKD1", "DSG2"])
def test_weak_revel(gene: str) -> None:
    """REVEL does not count in these genes. SpliceAI still does."""
    for revel in (0.0, 0.5, 0.9):
        row = replace(table(revel, 0.0), gene=gene)
        assert scores.pp3(BOOK, [MISSENSE], row).state == CANNOT_TELL
        assert scores.bp4(BOOK, [MISSENSE], row).state == CANNOT_TELL
    row = replace(table(0.1, 0.21), gene=gene)
    assert scores.pp3(BOOK, [MISSENSE], row).state == MET
    assert scores.bp4(BOOK, [MISSENSE], row).state == NOT_MET
    assert scores.bp4(BOOK, [SILENT], replace(row, spliceai=0.0)).state == MET


def test_one_place_at_an_edge() -> None:
    """One way to write the change that stands beside an intron is enough."""
    rows = [replace(MISSENSE, edge=9), replace(MISSENSE, edge=2)]
    for some in (rows, rows[::-1]):
        answer = scores.bp4(BOOK, some, table(0.1))
        assert answer.state == CANNOT_TELL
        assert answer.reason == "no_spliceai_at_the_edge_of_an_exon"
