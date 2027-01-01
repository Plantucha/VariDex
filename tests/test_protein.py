# SPDX-License-Identifier: Apache-2.0
"""The rules of a protein that is lost or has another length."""

from dataclasses import replace

import pytest

from varidex.rules import protein, rulebook
from varidex.rules import transcript as model
from varidex.rules.disease import Disease
from varidex.rules.protein import Around, KnownChanges, Region
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
SURE = Disease(True, frozenset({"dominant"}), sure=True)
MODERATE = replace(SURE, sure=False)
NO_LINK = Disease(False, frozenset())
KNOWN = KnownChanges("2027-01-01", null=3, missense=5, all=29, exons=2)
DECAYS = Loss(model.STOP_GAINED, decays=True, share=0.5)
STAYS = Loss(model.FRAMESHIFT, decays=False, share=0.5)
SITE = Loss(model.SPLICE, decays=True, share=0.5)
SHORT = Loss(model.SPLICE, decays=False, share=0.5, length_change=-20)
AROUND = Around("made-up 1", clinical_start=False, other_starts=2)
LONGER = Loss(model.STOP_LOST, length_change=8)
IN_FRAME = Loss(model.IN_FRAME, length_change=-2)
PLAIN = Region("made-up 1", phylop=5.0)


def pvs1(
    *losses: Loss,
    disease: Disease = SURE,
    known: KnownChanges = KNOWN,
    around: Around = AROUND,
) -> tuple[str, str | None]:
    """Give the state and the strength."""
    answer = protein.pvs1(BOOK, losses, disease, known, around)
    return answer.state, answer.strength


@pytest.mark.parametrize(
    ("loss", "strength"),
    [
        (DECAYS, "very_strong"),
        (SITE, "very_strong"),
        (replace(DECAYS, stops=False, decays=None), "very_strong"),
        (Loss(model.STOP_LOST, stops=False), "very_strong"),
        (STAYS, "strong"),
        (replace(STAYS, share=0.101), "strong"),
        (replace(STAYS, share=0.1), "moderate"),
        # The stop stands early, and nothing behind it can start the protein again.
        (replace(DECAYS, early_stop=100), "very_strong"),
        # It can start again. The part before the new start counts, not the rest.
        (replace(DECAYS, early_stop=100, next_start=9, start_share=0.05), "moderate"),
        (replace(DECAYS, early_stop=100, next_start=9, start_share=0.2), "strong"),
        (replace(DECAYS, early_stop=101, next_start=9), "very_strong"),
        # The frame breaks behind the lost exon: page 9 asks for nothing more.
        (replace(SITE, decays=False), "strong"),
    ],
)
def test_strength(loss: Loss, strength: str) -> None:
    """Each branch of the tree gives its strength."""
    assert pvs1(loss) == ("met", strength)


@pytest.mark.parametrize(
    ("before", "answer"),
    [
        (None, ("cannot_tell", None)),
        (0, ("met", "supporting")),
        (1, ("met", "moderate")),
    ],
)
def test_start_lost(before: int | None, answer: tuple[str, str | None]) -> None:
    """A harmful change before the next start shows that the lost part matters."""
    known = replace(KNOWN, before_next_start=before)
    for loss in (
        Loss(model.START_LOST, next_start=9, start_share=0.05),
        # No other start: the whole protein is the lost part, and not more than this.
        Loss(model.START_LOST),
    ):
        assert pvs1(loss, known=known) == answer


@pytest.mark.parametrize(
    ("clinical", "state"), [(None, "cannot_tell"), (True, "not_met"), (False, "met")]
)
def test_start_of_another_transcript(clinical: bool | None, state: str) -> None:
    """A lost start does no harm when a clinical transcript has its own start."""
    around = replace(AROUND, clinical_start=clinical)
    known = replace(KNOWN, before_next_start=1)
    answer = protein.pvs1(BOOK, [Loss(model.START_LOST)], SURE, known, around)
    assert answer.state == state
    if state == "met":
        assert answer.evidence[2].value == "clinical=False, others=2"


@pytest.mark.parametrize(
    ("share", "count", "answer"),
    [
        (0.101, 1, ("met", "strong")),
        (0.101, 0, ("met", "moderate")),
        (0.101, None, ("cannot_tell", None)),
        (0.1, 1, ("met", "moderate")),
        (0.1, None, ("met", "moderate")),
    ],
)
def test_lost_exon_in_frame(
    share: float, count: int | None, answer: tuple[str, str | None]
) -> None:
    """A large part is not enough. A harmful change in it must show that it matters."""
    known = replace(KNOWN, in_the_exon=count)
    assert pvs1(replace(SHORT, share=share), known=known) == answer


def test_not_checked() -> None:
    """The answer names what nobody looked at."""
    found = protein.pvs1(BOOK, [DECAYS], SURE, KNOWN, AROUND).not_checked
    assert found == protein.NOT_CHECKED
    found = protein.pvs1(BOOK, [DECAYS, SITE], SURE, KNOWN, AROUND).not_checked
    assert found == (*protein.NOT_CHECKED, "hidden_splice_site")


@pytest.mark.parametrize(
    ("change", "score", "state"),
    [
        ("T>C", None, "cannot_tell"),
        ("T>C", 0.79, "not_met"),
        ("T>C", 0.8, "met"),
        ("T>A", None, "met"),
        ("C>T", 0.9, "not_met"),
    ],
)
def test_gc_site(change: str, score: float | None, state: str) -> None:
    """A donor site with GC can work, so T>C needs a high score."""
    site = replace(SITE, letter_change=change)
    assert pvs1(site, around=replace(AROUND, spliceai=score))[0] == state


def test_weakest_place_counts() -> None:
    """A deletion at an edge has two answers, and the weaker one is the answer."""
    small = replace(STAYS, share=0.05)
    assert pvs1(DECAYS, small) == pvs1(small, DECAYS) == ("met", "moderate")
    # Here the order of the strengths is not the order of the letters of the reasons.
    again = replace(DECAYS, early_stop=100, next_start=9, start_share=0.05)
    assert pvs1(DECAYS, again) == pvs1(again, DECAYS) == ("met", "moderate")
    unclear = Loss(model.NOT_CLEAR, "a_whole_exon")
    assert pvs1(DECAYS, unclear) == ("cannot_tell", None)
    assert pvs1(DECAYS, unclear, IN_FRAME) == ("not_met", None)
    assert pvs1() == ("not_met", None)


@pytest.mark.parametrize("kind", [model.MISSENSE, model.IN_FRAME, model.OUTSIDE])
def test_not_cut(kind: str) -> None:
    """A protein that is not cut gives no PVS1. Nor does one that goes on."""
    assert pvs1(Loss(kind)) == ("not_met", None)
    assert pvs1(LONGER) == ("not_met", None)


def test_mechanism() -> None:
    """Without the full evidence for the loss as a cause, two levels go."""
    lower = ("met", "moderate")
    assert pvs1(DECAYS, disease=MODERATE) == lower
    assert pvs1(DECAYS, known=replace(KNOWN, null=2, all=5)) == lower
    assert pvs1(DECAYS, known=replace(KNOWN, all=30)) == lower
    assert pvs1(STAYS, disease=MODERATE) == ("met", "supporting")
    small = replace(STAYS, share=0.05)
    assert pvs1(small, disease=MODERATE) == ("not_met", None)


def test_no_mechanism() -> None:
    """No proven disease, one null change, or one exon only: no answer."""
    nothing = ("cannot_tell", None)
    assert pvs1(DECAYS, disease=NO_LINK) == nothing
    assert pvs1(DECAYS, known=replace(KNOWN, null=1, all=1)) == nothing
    assert pvs1(DECAYS, known=replace(KNOWN, null=0, all=0)) == nothing
    one = replace(KNOWN, exons=1)
    assert pvs1(DECAYS, known=one) == nothing
    assert pvs1(DECAYS, known=replace(one, one_exon=True)) == ("met", "very_strong")


def test_evidence() -> None:
    """The answer shows the numbers of ClinVar."""
    answer = protein.pvs1(BOOK, [DECAYS], SURE, KNOWN, AROUND)
    assert answer.reason == "the_rna_decays"
    assert answer.evidence[1].value == (
        "pathogenic: null=3, missense=5, all=29, exons=2; likely pathogenic too:"
        " before_next_start=None, in_the_exon=None"
    )


def test_pm4() -> None:
    """Another length in the same frame, in a conserved region that is no repeat."""
    single = replace(IN_FRAME, length_change=1)
    cases = [
        ((IN_FRAME,), PLAIN, "met", "moderate"),
        ((single,), PLAIN, "met", "supporting"),
        ((single, IN_FRAME), PLAIN, "met", "moderate"),
        ((LONGER,), Region("made-up 1"), "met", "moderate"),
        ((Loss(model.STOP_LOST, stops=False),), PLAIN, "not_met", None),
        ((IN_FRAME, DECAYS), PLAIN, "not_met", None),
        ((), PLAIN, "not_met", None),
        ((IN_FRAME, Loss(model.NOT_CLEAR, "why")), PLAIN, "cannot_tell", None),
        ((IN_FRAME,), replace(PLAIN, phylop=None), "cannot_tell", None),
        ((IN_FRAME,), replace(PLAIN, phylop=0.1), "met", "moderate"),
        ((IN_FRAME,), replace(PLAIN, phylop=0.09), "not_met", None),
        (
            (IN_FRAME,),
            replace(PLAIN, repeat_classes=frozenset({"SINE"})),
            "not_met",
            None,
        ),
    ]
    for losses, region, state, strength in cases:
        answer = protein.pm4(BOOK, losses, region)
        assert (answer.state, answer.strength) == (state, strength), losses


def test_bp3() -> None:
    """A change of length in a repeat, and a source that knows no function there."""
    repeat = replace(PLAIN, repeat_classes=frozenset({"Simple_repeat"}))
    free = replace(repeat, has_function=False)
    cases = [
        ((IN_FRAME,), free, "met"),
        ((IN_FRAME,), repeat, "cannot_tell"),
        ((IN_FRAME,), replace(free, has_function=True), "not_met"),
        ((IN_FRAME,), replace(PLAIN, has_function=False), "not_met"),
        ((DECAYS,), free, "not_met"),
        ((IN_FRAME, DECAYS), free, "not_met"),
        ((Loss(model.NOT_CLEAR, "why"),), free, "cannot_tell"),
    ]
    for losses, region, state in cases:
        assert protein.bp3(losses, region).state == state, (losses, region)
