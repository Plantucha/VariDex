# SPDX-License-Identifier: Apache-2.0
"""The rules that read other harmful changes at the same amino acid: PS1, PM5 and PM1.

The record of the tested change never counts. It would prove a class with itself.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules import transcript
from varidex.rules.answer import CANNOT_TELL, MET, NOT_MET, Answer, Evidence, Versions
from varidex.rules.protein import NULL_KINDS
from varidex.rules.rulebook import Rulebook
from varidex.rules.scores import WEAK
from varidex.rules.transcript import Loss

PATHOGENIC = "Pathogenic"
HARMFUL = frozenset({PATHOGENIC, "Likely_pathogenic"})
# The list of changes holds the harmful ones only.
NOT_CHECKED = ("harmless_records_of_the_same_amino_acid",)


@dataclass(frozen=True)
class Judged:
    """The change that the rules judge.

    Attributes:
        name: Place and letters, as in `chr1-5-A-G`.
        gene: Name of the gene. REVEL is silent for some genes.
        records: Each number that ClinVar has for it.
        losses: What the change does to the protein.
        revel: REVEL of the transcript. None when no table holds one.
        spliceai: The largest of the four differences of SpliceAI.
    """

    name: str
    gene: str
    records: frozenset[int]
    losses: tuple[Loss, ...]
    revel: float | None = None
    spliceai: float | None = None


@dataclass(frozen=True)
class Other:
    """One harmful record of ClinVar, in the same transcript.

    Attributes:
        name: Place and letters of the change.
        record: Its number at ClinVar.
        classes: Each class that the record names.
        stars: Stars of the record.
        losses: What the change does to the protein.
        revel: REVEL of the change.
        spliceai: The largest of the four differences of SpliceAI.
    """

    name: str
    record: int
    classes: frozenset[str]
    stars: int
    losses: tuple[Loss, ...]
    revel: float | None = None
    spliceai: float | None = None

    @property
    def sure(self) -> bool:
        """Say whether each class of the record is `Pathogenic`."""
        return self.classes == {PATHOGENIC}

    def fact(self, version: str) -> Evidence:
        """Name the record as evidence."""
        found = _amino_acid("", self.losses)
        change = self.name
        if not isinstance(found, Answer):
            number, old, new = found
            change = f"{old}{number}{new}"
        text = (
            f"record={self.record}, change={change},"
            f" classes={'/'.join(sorted(self.classes))}, stars={self.stars},"
            f" revel={self.revel}, spliceai={self.spliceai}"
        )
        return Evidence("clinvar", version, text)


def harmful(book: Rulebook, tested: Judged, others: Iterable[Other]) -> list[Other]:
    """Keep the harmful records with enough stars, without those of the tested change.

    Each rule that reads ClinVar reads it here, so no change can prove itself.
    """
    return [
        other
        for other in others
        if other.name != tested.name
        and other.record not in tested.records
        and other.classes
        and other.classes <= HARMFUL
        and book.limits["clinvar.stars"].holds(other.stars)
    ]


def by_amino_acid(book: Rulebook, rows: Iterable[Other]) -> list[Other]:
    """Keep the records that can say something about an amino acid.

    A change that breaks the cut of the RNA says nothing about it.
    """
    return [row for row in rows if not _cuts(book, row.spliceai)]


def _usable(book: Rulebook, tested: Judged, others: Iterable[Other]) -> list[Other]:
    """Keep the other records that can be evidence for an amino acid."""
    return by_amino_acid(book, harmful(book, tested, others))


def _cuts(book: Rulebook, spliceai: float | None) -> bool:
    """Say whether SpliceAI sees a new cut of the RNA."""
    return spliceai is not None and book.limits["pp3.spliceai"].holds(spliceai)


def _substitution(name: str) -> bool:
    """Say whether a change gives as many letters as it takes."""
    _, _, ref, alt = name.split("-")
    return len(ref) == len(alt)


def _amino_acid(rule: str, losses: tuple[Loss, ...]) -> tuple[int, str, str] | Answer:
    """Give the one amino acid that is another one, or the answer without it."""
    kind, reason = transcript.one_kind(list(losses))
    if kind == transcript.NOT_CLEAR:
        return Answer(rule, CANNOT_TELL, reason)
    if kind != transcript.MISSENSE:
        return Answer(rule, NOT_MET, "no_other_amino_acid")
    loss, *more = losses
    if more or len(loss.amino_acids) != 1:
        return Answer(rule, NOT_MET, "more_than_one_amino_acid")
    return loss.amino_acids[0]


def ps1(
    book: Rulebook, tested: Judged, others: Iterable[Other], versions: Versions
) -> Answer:
    """PS1: another change gives the same amino acid, and it is harmful.

    For a lost start, each other substitution that loses the start counts.

    Args:
        book: The rules file.
        tested: The change to judge.
        others: Harmful records of the same transcript.
        versions: Version of each table.
    """
    rows = _usable(book, tested, others)
    kind, _ = transcript.one_kind(list(tested.losses))
    if kind == transcript.START_LOST:
        if not _substitution(tested.name):
            return Answer("PS1", NOT_MET, "not_a_substitution")
        same = [
            row
            for row in rows
            if transcript.one_kind(list(row.losses))[0] == kind
            and _substitution(row.name)
        ]
    else:
        found = _amino_acid("PS1", tested.losses)
        if isinstance(found, Answer):
            return found
        same = [row for row in rows if _amino_acid("", row.losses) == found]
    if not same:
        return Answer("PS1", NOT_MET, "no_other_harmful_change_like_it")
    best = max(same, key=lambda row: (row.sure, row.stars, -row.record))
    splice = versions.score("spliceai", tested.spliceai)
    facts = (best.fact(versions.clinvar), splice)
    if _cuts(book, tested.spliceai):
        return Answer("PS1", NOT_MET, "the_rna_can_be_cut_wrongly", evidence=facts)
    level = "strong" if best.sure else "moderate"
    return Answer("PS1", MET, "same_amino_acid", level, facts, NOT_CHECKED)


def pm5(
    book: Rulebook, tested: Judged, others: Iterable[Other], versions: Versions
) -> Answer:
    """PM5: another harmful change gives a third amino acid at the same place.

    The tested change must have a REVEL that is as high as that of the other one.
    """
    found = _amino_acid("PM5", tested.losses)
    if isinstance(found, Answer):
        return found
    same = []
    for row in _usable(book, tested, others):
        other = _amino_acid("", row.losses)
        if not isinstance(other, Answer) and other[0] == found[0] and other != found:
            same.append(row)
    if not same:
        return Answer("PM5", NOT_MET, "no_other_harmful_change_at_the_place")
    scores = (
        versions.score("revel", tested.revel),
        versions.score("spliceai", tested.spliceai),
    )
    facts = (*(row.fact(versions.clinvar) for row in same), *scores)
    if _cuts(book, tested.spliceai):
        return Answer("PM5", NOT_MET, "the_rna_can_be_cut_wrongly", evidence=facts)
    if tested.gene in book.weak_revel:
        return Answer("PM5", CANNOT_TELL, WEAK, evidence=facts)
    below = []
    for row in sorted(same, key=lambda row: (not row.sure, -row.stars, row.record)):
        if tested.revel is None or row.revel is None:
            continue
        below.append(row)
        if tested.revel >= row.revel:
            level = "moderate" if row.sure else "supporting"
            one = (row.fact(versions.clinvar), *scores)
            reason = "another_amino_acid_at_the_place"
            return Answer("PM5", MET, reason, level, one, NOT_CHECKED)
    if len(below) < len(same):
        return Answer("PM5", CANNOT_TELL, "no_revel_to_compare", evidence=facts)
    return Answer("PM5", NOT_MET, "the_other_change_is_worse", evidence=facts)


def pm1(tested: Judged) -> Answer:
    """PM1: the place is a hot spot. We have no list of hot spots with a source."""
    kind, reason = transcript.one_kind(list(tested.losses))
    if kind == transcript.NOT_CLEAR:
        return Answer("PM1", CANNOT_TELL, reason)
    if kind in NULL_KINDS:
        return Answer("PM1", NOT_MET, "not_for_a_cut_protein")
    if kind not in {transcript.MISSENSE, transcript.IN_FRAME}:
        return Answer("PM1", NOT_MET, "no_other_amino_acid")
    return Answer("PM1", CANNOT_TELL, "no_list_of_hot_spots")
