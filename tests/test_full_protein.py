# SPDX-License-Identifier: Apache-2.0
"""The complete answers of PVS1, PM4 and BP3: each fact with its source."""

from dataclasses import replace

import pytest
from full_answer import full

from varidex.rules import protein, rulebook
from varidex.rules import transcript as model
from varidex.rules.disease import Disease
from varidex.rules.protein import Around, KnownChanges, Region
from varidex.rules.transcript import Loss

BOOK = rulebook.load()
SURE = Disease(True, frozenset({"dominant"}), sure=True)
KNOWN = KnownChanges("2027-01-01", 6, 1, 12, 3, False, 5, 2)
AROUND = Around("genes 116", 0.9, False, 4)
NOT_CUT = "other_transcripts_without_the_part cut_protein_in_healthy_people"
MODEL = "\ntranscript_model ACGS 2024 v1.2, file 1: "
CLINVAR = (
    "\nclinvar_of_the_gene 2027-01-01: pathogenic: null=6, missense=1, all=12,"
    " exons=3; likely pathogenic too: before_next_start=5, in_the_exon=2"
)
STARTS = "\nother_starts genes 116: clinical=False, others=4"
DECAYS = Loss(model.STOP_GAINED, decays=True, share=0.5)
STAYS = Loss(model.FRAMESHIFT, decays=False, share=0.05)
START = Loss(model.START_LOST)
SITE = Loss(model.SPLICE, decays=True)
SHORT = Loss(model.SPLICE, decays=False, share=0.2, length_change=-9)
EARLY = replace(DECAYS, early_stop=100, next_start=9, start_share=0.2)
UNCLEAR = Loss(model.NOT_CLEAR, "a_whole_exon")
CLEAN = replace(KNOWN, before_next_start=0, in_the_exon=0)
NO_COUNT = replace(KNOWN, before_next_start=None, in_the_exon=None)


@pytest.mark.parametrize(
    ("loss", "known", "reason"),
    [
        (DECAYS, KNOWN, "the_rna_decays very_strong"),
        (STAYS, KNOWN, "the_rna_stays_and_a_small_part_is_lost moderate"),
        (
            replace(STAYS, share=0.2),
            KNOWN,
            "the_rna_stays_and_a_large_part_is_lost strong",
        ),
        (EARLY, KNOWN, "a_new_start_is_possible_and_a_large_part_is_lost strong"),
        (
            replace(EARLY, start_share=0.05),
            KNOWN,
            "a_new_start_is_possible_and_a_small_part_is_lost moderate",
        ),
        (replace(EARLY, next_start=None), KNOWN, "the_rna_decays very_strong"),
        (Loss(model.STOP_LOST, stops=False), KNOWN, "no_stop_at_all very_strong"),
        (replace(STAYS, stops=False), KNOWN, "no_stop_at_all very_strong"),
    ],
)
def test_pvs1_met(loss: Loss, known: KnownChanges, reason: str) -> None:
    """PVS1 names the branch of the tree and the numbers of the gene."""
    found = full(protein.pvs1(BOOK, [loss], SURE, known, AROUND))
    assert (
        found
        == f"PVS1 met {reason} | {NOT_CUT}{MODEL}{reason.split(maxsplit=1)[0]}{CLINVAR}"
    )


@pytest.mark.parametrize(
    ("loss", "known", "reason"),
    [
        (SITE, KNOWN, "the_rna_decays very_strong"),
        (SHORT, KNOWN, "one_exon_is_lost_and_a_large_part_is_lost strong"),
        (
            replace(SHORT, share=0.1),
            KNOWN,
            "one_exon_is_lost_and_a_small_part_is_lost moderate",
        ),
        (
            SHORT,
            CLEAN,
            "a_large_part_is_lost_and_nothing_shows_that_it_matters moderate",
        ),
    ],
)
def test_pvs1_at_a_splice_site(loss: Loss, known: KnownChanges, reason: str) -> None:
    """A lost splice site leaves one more question open."""
    found = full(protein.pvs1(BOOK, [loss], SURE, known, AROUND)).split("\n")
    assert found[0] == f"PVS1 met {reason} | {NOT_CUT} hidden_splice_site"
    assert found[1] == f"{MODEL.strip()} {reason.split(maxsplit=1)[0]}"


@pytest.mark.parametrize(
    ("known", "reason"),
    [
        (KNOWN, "start_is_lost_and_the_lost_part_matters moderate"),
        (CLEAN, "start_is_lost supporting"),
    ],
)
def test_pvs1_of_a_lost_start(known: KnownChanges, reason: str) -> None:
    """A lost start names the other starts too."""
    found = full(protein.pvs1(BOOK, [START], SURE, known, AROUND))
    assert found.startswith(
        f"PVS1 met {reason} | {NOT_CUT}{MODEL}{reason.split(maxsplit=1)[0]}"
    )
    assert found.endswith(STARTS)


@pytest.mark.parametrize(
    ("losses", "known", "around", "answer"),
    [
        ([], KNOWN, AROUND, "not_met no_coding_transcript"),
        ([DECAYS, UNCLEAR], KNOWN, AROUND, "cannot_tell a_whole_exon"),
        ([Loss(model.INTRON)], KNOWN, AROUND, "not_met the_protein_is_not_cut"),
        (
            # The weakest answer of all places counts.
            [UNCLEAR, Loss(model.INTRON)],
            KNOWN,
            AROUND,
            "not_met the_protein_is_not_cut",
        ),
        (
            [Loss(model.STOP_LOST, length_change=2)],
            KNOWN,
            AROUND,
            "not_met the_protein_is_not_cut",
        ),
        (
            [START],
            KNOWN,
            replace(AROUND, clinical_start=None),
            "cannot_tell other_starts_not_known",
        ),
        (
            [START],
            KNOWN,
            replace(AROUND, clinical_start=True),
            "not_met another_transcript_has_its_own_start",
        ),
        (
            [START],
            NO_COUNT,
            AROUND,
            "cannot_tell changes_before_the_next_start_not_known",
        ),
        ([SHORT], NO_COUNT, AROUND, "cannot_tell changes_in_the_exon_not_known"),
        (
            [replace(SITE, letter_change="C>T")],
            KNOWN,
            AROUND,
            "not_met the_site_becomes_better",
        ),
        (
            [replace(SITE, letter_change="T>C")],
            KNOWN,
            replace(AROUND, spliceai=None),
            "cannot_tell no_spliceai_for_a_gc_site",
        ),
        (
            [replace(SITE, letter_change="T>C")],
            KNOWN,
            replace(AROUND, spliceai=0.79),
            "not_met a_gc_site_can_work",
        ),
        (
            [replace(STAYS, share=None)],
            KNOWN,
            AROUND,
            "cannot_tell lost_part_not_known",
        ),
    ],
)
def test_pvs1_with_no_level(
    losses: list[Loss], known: KnownChanges, around: Around, answer: str
) -> None:
    """PVS1 says why it gives no level."""
    assert full(protein.pvs1(BOOK, losses, SURE, known, around)) == f"PVS1 {answer} -"


def test_pvs1_and_the_gene() -> None:
    """PVS1 says what it does not know about the gene."""
    nobody = Disease(False, frozenset())
    found = protein.pvs1(BOOK, [DECAYS], nobody, KNOWN, AROUND)
    assert full(found) == "PVS1 cannot_tell no_proven_link_with_a_disease -"
    few = replace(KNOWN, null=1)
    found = protein.pvs1(BOOK, [DECAYS], SURE, few, AROUND)
    text = CLINVAR.replace("null=6", "null=1")
    assert full(found) == f"PVS1 cannot_tell loss_as_a_cause_not_known -{text}"
    # Two levels down from "moderate" leaves nothing.
    two = replace(KNOWN, null=2)
    found = protein.pvs1(BOOK, [STAYS], SURE, two, AROUND)
    text = CLINVAR.replace("null=6", "null=2")
    assert full(found) == f"PVS1 not_met too_weak_for_a_point -{text}"


REGION = Region("phylop 1", frozenset(), 0.5, None)
REPEAT = replace(REGION, repeat_classes=frozenset({"Satellite", "LINE"}))
SHORTER = Loss(model.IN_FRAME, length_change=-3)
ONE = Loss(model.IN_FRAME, length_change=1)
LONGER = Loss(model.STOP_LOST, length_change=7)
OTHER_LENGTH = "no_other_length_in_the_same_frame"


@pytest.mark.parametrize(
    ("losses", "region", "expected"),
    [
        ([SHORTER, UNCLEAR], REGION, "cannot_tell a_whole_exon -"),
        ([DECAYS], REGION, f"not_met {OTHER_LENGTH} -"),
        ([SHORTER, LONGER], REGION, f"not_met {OTHER_LENGTH} -"),
        ([replace(LONGER, stops=False)], REGION, f"not_met {OTHER_LENGTH} -"),
        ([LONGER], REPEAT, f"met stop_is_lost moderate{MODEL}amino_acids=7"),
        ([SHORTER], REPEAT, f"not_met in_a_repeat -{MODEL}amino_acids=3"),
        (
            [SHORTER],
            replace(REGION, phylop=None),
            f"cannot_tell conservation_not_known -{MODEL}amino_acids=3",
        ),
        (
            [SHORTER],
            replace(REGION, phylop=0.0),
            f"not_met not_conserved -{MODEL}amino_acids=3\nregion phylop 1: phylop=0.0",
        ),
        (
            # The largest of all ways to write the change counts.
            [ONE, SHORTER],
            REGION,
            (
                f"met several_amino_acids moderate{MODEL}amino_acids=3"
                "\nregion phylop 1: phylop=0.5"
            ),
        ),
        (
            [ONE],
            REGION,
            (
                f"met one_amino_acid supporting{MODEL}amino_acids=1"
                "\nregion phylop 1: phylop=0.5"
            ),
        ),
        (
            [replace(ONE, length_change=None)],
            REGION,
            (
                f"met one_amino_acid supporting{MODEL}amino_acids=0"
                "\nregion phylop 1: phylop=0.5"
            ),
        ),
    ],
)
def test_pm4(losses: list[Loss], region: Region, expected: str) -> None:
    """PM4 names the new length and the place."""
    assert full(protein.pm4(BOOK, losses, region)) == f"PM4 {expected}"


CLASSES = "\nregion phylop 1: repeats=LINE,Satellite"


@pytest.mark.parametrize(
    ("losses", "region", "expected"),
    [
        ([SHORTER, UNCLEAR], REPEAT, "cannot_tell a_whole_exon -"),
        ([LONGER], REPEAT, f"not_met {OTHER_LENGTH} -"),
        ([SHORTER], REGION, "not_met not_in_a_repeat -"),
        (
            [SHORTER],
            REPEAT,
            f"cannot_tell function_of_the_region_not_known -{CLASSES}",
        ),
        (
            [SHORTER],
            replace(REPEAT, has_function=True),
            f"not_met the_region_has_a_function -{CLASSES}",
        ),
        (
            [SHORTER],
            replace(REPEAT, has_function=False),
            f"met in_a_repeat supporting{CLASSES}",
        ),
    ],
)
def test_bp3(losses: list[Loss], region: Region, expected: str) -> None:
    """BP3 names the repeats in a fixed order."""
    assert full(protein.bp3(losses, region)) == f"BP3 {expected}"
