# SPDX-License-Identifier: Apache-2.0
"""The rules of a protein that is lost or has another length: PVS1, PM4 and BP3."""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules import transcript
from varidex.rules.answer import CANNOT_TELL, MET, NOT_MET, Answer, Evidence
from varidex.rules.disease import Disease
from varidex.rules.rulebook import Rulebook
from varidex.rules.transcript import Loss

LEVELS = ("very_strong", "strong", "moderate", "supporting")
NULL_KINDS = frozenset(
    {
        transcript.STOP_GAINED,
        transcript.FRAMESHIFT,
        transcript.SPLICE,
        transcript.START_LOST,
    }
)
# Abou Tayoun 2018 asks for these, and we have no table for them.
NOT_CHECKED = ("other_transcripts_without_the_part", "cut_protein_in_healthy_people")
HIDDEN_SITE = "hidden_splice_site"


@dataclass(frozen=True)
class KnownChanges:
    """What ClinVar knows about the changes of a gene, without the tested change.

    The first four numbers count records with enough stars that say `Pathogenic` only.
    The last two also count `Likely pathogenic`. ClinVar does not say which of them used
    PVS1 itself.

    Attributes:
        version: Date of ClinVar.
        null: Changes that stop the protein, if our model says that the RNA decays.
        missense: Changes that give another amino acid.
        all: Changes of each kind.
        exons: Number of different exons that hold the null changes.
        one_exon: The gene has one exon only.
        before_next_start: Changes before the next place where the protein can start, or
            in the whole protein when there is no such place. None when nobody counted.
        in_the_exon: Changes in the exon of a lost splice site that do not cut the
            protein. None when nobody counted.
    """

    version: str
    null: int
    missense: int
    all: int
    exons: int
    one_exon: bool = False
    before_next_start: int | None = None
    in_the_exon: int | None = None

    def fact(self) -> Evidence:
        """Name the numbers as evidence."""
        text = (
            f"pathogenic: null={self.null}, missense={self.missense}, all={self.all},"
            f" exons={self.exons}; likely pathogenic too:"
            f" before_next_start={self.before_next_start},"
            f" in_the_exon={self.in_the_exon}"
        )
        return Evidence("clinvar_of_the_gene", self.version, text)


@dataclass(frozen=True)
class Around:
    """What PVS1 must know beside the transcript itself.

    Attributes:
        version: Versions of the tables.
        spliceai: The largest of the four differences of SpliceAI.
        clinical_start: A MANE Plus Clinical transcript of the gene has another start.
            None when nobody looked.
        other_starts: Number of the other coding transcripts that have another start.
    """

    version: str
    spliceai: float | None = None
    clinical_start: bool | None = None
    other_starts: int | None = None

    def fact(self) -> Evidence:
        """Name the other starts as evidence."""
        text = f"clinical={self.clinical_start}, others={self.other_starts}"
        return Evidence("other_starts", self.version, text)


@dataclass(frozen=True)
class Region:
    """What the public tables say about the place of a change.

    Attributes:
        version: Versions of the tables.
        repeat_classes: Classes of RepeatMasker at the place.
        phylop: How conserved the place is. None when no table says so.
        has_function: The region has a known function. None when no source says so.
    """

    version: str
    repeat_classes: frozenset[str] = frozenset()
    phylop: float | None = None
    has_function: bool | None = None

    def fact(self, name: str, value: object) -> Evidence:
        """Name one value as evidence."""
        return Evidence("region", self.version, f"{name}={value}")


# The state, the reason and the level of one way to write the change.
_Part = tuple[str, str, str | None]


def _steps_down(book: Rulebook, disease: Disease, known: KnownChanges) -> int | None:
    """Say how many levels PVS1 loses, or None when the mechanism is not known."""
    limits = book.limits
    exons = known.one_exon or limits["pvs1.null_exons"].holds(known.exons)
    share = known.null / known.all if known.all else 0.0
    full = limits["pvs1.null_changes"].holds(known.null) and exons
    if disease.sure and full and limits["pvs1.null_share"].holds(share):
        return 0
    lower = limits["pvs1.null_changes_lower"].holds(known.null) and exons
    if disease.proven and lower:
        # A mouse without the gene can make this one level. We have no list of them.
        return 2
    return None


def _by_share(book: Rulebook, share: float | None, reason: str) -> _Part:
    """Give the level of a protein that is made and misses a part."""
    if share is None:
        return CANNOT_TELL, "lost_part_not_known", None
    if book.limits["pvs1.protein_share"].holds(share):
        return MET, f"{reason}_and_a_large_part_is_lost", "strong"
    return MET, f"{reason}_and_a_small_part_is_lost", "moderate"


def _start(known: KnownChanges, around: Around) -> _Part:
    """Give the level when the first letters of the protein are lost.

    Figure 1 on page 17 permits "moderate" at most, also with no other start.
    """
    if around.clinical_start is None:
        return CANNOT_TELL, "other_starts_not_known", None
    if around.clinical_start:
        return NOT_MET, "another_transcript_has_its_own_start", None
    if known.before_next_start is None:
        return CANNOT_TELL, "changes_before_the_next_start_not_known", None
    if known.before_next_start:
        return MET, "start_is_lost_and_the_lost_part_matters", "moderate"
    return MET, "start_is_lost", "supporting"


def _short(book: Rulebook, loss: Loss, known: KnownChanges) -> _Part:
    """Give the level of a protein that misses one exon and stays the same behind it.

    Page 9 asks for evidence that the lost part matters.
    """
    found = _by_share(book, loss.share, "one_exon_is_lost")
    if found[2] != "strong":
        return found
    if known.in_the_exon is None:
        return CANNOT_TELL, "changes_in_the_exon_not_known", None
    if known.in_the_exon:
        return found
    return MET, "a_large_part_is_lost_and_nothing_shows_that_it_matters", "moderate"


def _level(book: Rulebook, loss: Loss, known: KnownChanges, around: Around) -> _Part:
    """Go through the decision tree for one way to write the change."""
    if loss.kind == transcript.NOT_CLEAR:
        return CANNOT_TELL, loss.reason, None
    if loss.kind == transcript.STOP_LOST and not loss.stops:
        return MET, "no_stop_at_all", "very_strong"
    if loss.kind not in NULL_KINDS:
        return NOT_MET, "the_protein_is_not_cut", None
    if loss.kind == transcript.START_LOST:
        return _start(known, around)
    if loss.letter_change == "C>T":
        return NOT_MET, "the_site_becomes_better", None
    if loss.letter_change == "T>C":
        if around.spliceai is None:
            return CANNOT_TELL, "no_spliceai_for_a_gc_site", None
        if not book.limits["pvs1.plus_2_t_to_c_spliceai"].holds(around.spliceai):
            return NOT_MET, "a_gc_site_can_work", None
    if not loss.stops:
        return MET, "no_stop_at_all", "very_strong"
    if loss.kind == transcript.SPLICE and loss.length_change is not None:
        return _short(book, loss, known)
    if not loss.decays:
        return _by_share(book, loss.share, "the_rna_stays")
    early = loss.early_stop
    if early is not None and book.limits["pvs1.start_bases"].holds(early):
        if loss.next_start is None:
            return MET, "the_rna_decays", "very_strong"
        # The protein can start again behind the stop, and misses the first part.
        return _by_share(book, loss.start_share, "a_new_start_is_possible")
    return MET, "the_rna_decays", "very_strong"


def pvs1(
    book: Rulebook,
    losses: Iterable[Loss],
    disease: Disease,
    known: KnownChanges,
    around: Around,
) -> Answer:
    """PVS1: the change stops the protein, and the loss of the gene causes a disease.

    A deletion at the edge of an exon can stand at several places. The weakest answer
    of all places counts.
    """
    rows = list(losses)
    parts = [_level(book, loss, known, around) for loss in rows]
    if not parts:
        return Answer("PVS1", NOT_MET, "no_coding_transcript")
    for state in (NOT_MET, CANNOT_TELL):
        for found, reason, _ in parts:
            if found == state:
                return Answer("PVS1", state, reason)
    _, reason, level = max(parts, key=lambda part: LEVELS.index(part[2] or LEVELS[0]))
    if not disease.proven:
        return Answer("PVS1", CANNOT_TELL, "no_proven_link_with_a_disease")
    down = _steps_down(book, disease, known)
    if down is None:
        reason = "loss_as_a_cause_not_known"
        return Answer("PVS1", CANNOT_TELL, reason, evidence=(known.fact(),))
    place = LEVELS.index(level or LEVELS[0]) + down
    if place >= len(LEVELS):
        reason = "too_weak_for_a_point"
        return Answer("PVS1", NOT_MET, reason, evidence=(known.fact(),))
    facts: tuple[Evidence, ...] = (
        Evidence("transcript_model", book.version, reason),
        known.fact(),
    )
    kinds = {loss.kind for loss in rows}
    if transcript.START_LOST in kinds:
        facts = (*facts, around.fact())
    open_points: tuple[str, ...] = NOT_CHECKED
    if transcript.SPLICE in kinds:
        open_points = (*NOT_CHECKED, HIDDEN_SITE)
    return Answer("PVS1", MET, reason, LEVELS[place], facts, open_points)


def pm4(book: Rulebook, losses: Iterable[Loss], region: Region) -> Answer:
    """PM4: the protein has another length, in the same frame."""
    rows = list(losses)
    for row in rows:
        if row.kind == transcript.NOT_CLEAR:
            return Answer("PM4", CANNOT_TELL, row.reason)
    kinds = {row.kind for row in rows}
    longer = kinds == {transcript.STOP_LOST} and all(row.stops for row in rows)
    if not longer and kinds != {transcript.IN_FRAME}:
        return Answer("PM4", NOT_MET, "no_other_length_in_the_same_frame")
    change = max(abs(row.length_change or 0) for row in rows)
    fact = Evidence("transcript_model", book.version, f"amino_acids={change}")
    if longer:
        return Answer("PM4", MET, "stop_is_lost", "moderate", (fact,))
    if region.repeat_classes:
        return Answer("PM4", NOT_MET, "in_a_repeat", evidence=(fact,))
    if region.phylop is None:
        return Answer("PM4", CANNOT_TELL, "conservation_not_known", evidence=(fact,))
    facts = (fact, region.fact("phylop", region.phylop))
    if not book.limits["pm4.phylop"].holds(region.phylop):
        return Answer("PM4", NOT_MET, "not_conserved", evidence=facts)
    single = book.limits["pm4.single_amino_acid"].holds(change)
    return Answer(
        "PM4",
        MET,
        "one_amino_acid" if single else "several_amino_acids",
        "supporting" if single else "moderate",
        facts,
    )


def bp3(losses: Iterable[Loss], region: Region) -> Answer:
    """BP3: a change of length in a repeat that has no known function."""
    rows = list(losses)
    for row in rows:
        if row.kind == transcript.NOT_CLEAR:
            return Answer("BP3", CANNOT_TELL, row.reason)
    if {row.kind for row in rows} != {transcript.IN_FRAME}:
        return Answer("BP3", NOT_MET, "no_other_length_in_the_same_frame")
    if not region.repeat_classes:
        return Answer("BP3", NOT_MET, "not_in_a_repeat")
    fact = region.fact("repeats", ",".join(sorted(region.repeat_classes)))
    if region.has_function is None:
        reason = "function_of_the_region_not_known"
        return Answer("BP3", CANNOT_TELL, reason, evidence=(fact,))
    if region.has_function:
        return Answer("BP3", NOT_MET, "the_region_has_a_function", evidence=(fact,))
    return Answer("BP3", MET, "in_a_repeat", "supporting", (fact,))
