# SPDX-License-Identifier: Apache-2.0
"""Ask each rule about one change in one gene, and then give the class."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from varidex.rules import (
    combine,
    frequency,
    gene_counts,
    known,
    protein,
    scores,
    transcript,
)
from varidex.rules.answer import Answer, Evidence, Versions
from varidex.rules.disease import Disease
from varidex.rules.frequency import Frequency
from varidex.rules.known import Judged, Other
from varidex.rules.protein import Around, KnownChanges, Region
from varidex.rules.rulebook import Rulebook
from varidex.rules.scores import Scores
from varidex.rules.transcript import Transcript

# Only these changes ask what ClinVar knows about the gene.
READS_CLINVAR = protein.NULL_KINDS | {transcript.STOP_LOST, transcript.MISSENSE}
NOBODY_READ = KnownChanges("not read", 0, 0, 0, 0)


@dataclass(frozen=True)
class Gene:
    """What the rules must know about a gene and its transcript.

    Attributes:
        name: Name of the gene.
        model: The transcript. None when it makes no protein.
        disease: The proven links with a disease.
        versions: Version of ClinVar, gnomAD and REVEL.
        tables: Versions of the tables that describe the place of a change.
        constraint: The missense Z score of gnomAD, or None.
        clinical_start: A MANE Plus Clinical transcript has another start.
        other_starts: Number of other coding transcripts that have another start.
        others: Gives the records of ClinVar in the transcript.
    """

    name: str
    model: Transcript | None
    disease: Disease
    versions: Versions
    tables: str
    constraint: Evidence | None
    clinical_start: bool
    other_starts: int
    others: Callable[[], Iterable[Other]]


@dataclass(frozen=True)
class Case:
    """One change of the person, as it stands in the gene.

    Attributes:
        tested: The change, its ClinVar numbers, its effect and two scores.
        at: What gnomAD says about the same letters.
        phylop_highest: PhyloP of the most conserved letter that the change touches.
            None when one of the letters has no value.
        phylop_mean: The mean of these letters, or None.
        clinvar_harmful: ClinVar calls the change harmful, with enough stars.
    """

    tested: Judged
    at: Frequency
    phylop_highest: float | None = None
    phylop_mean: float | None = None
    clinvar_harmful: bool = False


def _known(book: Rulebook, case: Case, gene: Gene) -> tuple[KnownChanges, list[Other]]:
    """Read ClinVar for the gene, if a rule asks for it."""
    kinds = {loss.kind for loss in case.tested.losses}
    if gene.model is None or not kinds & READS_CLINVAR:
        return NOBODY_READ, []
    others = list(gene.others())
    clinvar = gene.versions.clinvar
    found = gene_counts.known_changes(book, clinvar, gene.model, case.tested, others)
    return found, others


def answers(book: Rulebook, case: Case, gene: Gene) -> list[Answer]:
    """Ask each rule that the program can compute. None of them sees the class."""
    tested, disease = case.tested, gene.disease
    losses = tested.losses
    counts, others = _known(book, case, gene)
    score = Scores(
        gene.versions, gene.name, tested.revel, tested.spliceai, case.phylop_highest
    )
    region = Region(gene.tables, case.at.repeat_classes, case.phylop_mean)
    around = Around(
        gene.tables, tested.spliceai, gene.clinical_start, gene.other_starts
    )
    return [
        protein.pvs1(book, losses, disease, counts, around),
        known.ps1(book, tested, others, gene.versions),
        known.pm1(tested),
        frequency.pm2(book, case.at, disease),
        protein.pm4(book, losses, region),
        known.pm5(book, tested, others, gene.versions),
        scores.pp2(book, losses, disease, counts, gene.constraint),
        scores.pp3(book, losses, score),
        frequency.ba1(book, case.at),
        frequency.bs1(book, case.at, disease),
        frequency.bs2(book, case.at, disease),
        scores.bp1(book, losses, disease, counts, score),
        protein.bp3(losses, region),
        scores.bp4(book, losses, score),
        scores.bp7(book, losses, score),
    ]


def judge(
    book: Rulebook, case: Case, gene: Gene
) -> tuple[list[Answer], combine.Verdict]:
    """Ask each rule about a change, and then give the class.

    Returns:
        The answers of the rules that the program computes, and the verdict. The
        verdict also counts the rules that one genome can never answer.
    """
    found = answers(book, case, gene)
    limits = gene.disease.limits
    high = limits.dominant_high_penetrance if limits else None
    facts = combine.Gene(
        disease_link=gene.disease.proven,
        dominant_high_penetrance=high,
        clinvar_harmful=case.clinvar_harmful,
    )
    return found, combine.combine(book, [*combine.no_answer(book), *found], facts)
