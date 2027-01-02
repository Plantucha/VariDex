# SPDX-License-Identifier: Apache-2.0
"""The rules that read a score of a computer: PP2, PP3, BP1, BP4 and BP7.

REVEL judges one amino acid that is another one. SpliceAI judges a new cut of the RNA.
PhyloP says how conserved a place is. None of them is a laboratory result.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from varidex.rules import transcript
from varidex.rules.answer import CANNOT_TELL, MET, NOT_MET, Answer, Evidence, Versions
from varidex.rules.disease import Disease
from varidex.rules.protein import NULL_KINDS, KnownChanges
from varidex.rules.rulebook import Rulebook
from varidex.rules.transcript import Loss

# No score of ours judges a protein with another length.
NO_SCORE = frozenset({transcript.IN_FRAME, transcript.STOP_LOST})
# REVEL answers and no SpliceAI is there.
SPLICING = ("splicing",)
WEAK = "revel_works_badly_in_this_gene"
SILENT = frozenset({transcript.SYNONYMOUS, transcript.INTRON, transcript.UTR})


@dataclass(frozen=True)
class Scores:
    """The scores of one change. A score that no table holds is None.

    Attributes:
        versions: Version of each table.
        gene: Name of the gene. REVEL is silent for some genes.
        revel: REVEL of the transcript, from 0 to 1.
        spliceai: The largest of the four differences of SpliceAI, from 0 to 1.
        phylop: How conserved the place is.
    """

    versions: Versions
    gene: str
    revel: float | None = None
    spliceai: float | None = None
    phylop: float | None = None

    def facts(self, *names: str) -> tuple[Evidence, ...]:
        """Name scores as evidence. One that is absent stands there as `None`."""
        return tuple(self.versions.score(name, getattr(self, name)) for name in names)


def _no_question(rule: str, kind: str, reason: str) -> Answer | None:
    """Answer for a change that the scores do not judge."""
    if kind == transcript.NOT_CLEAR:
        return Answer(rule, CANNOT_TELL, reason)
    if kind in NULL_KINDS:
        return Answer(rule, NOT_MET, "pvs1_judges_this_change")
    if kind == transcript.OUTSIDE:
        return Answer(rule, NOT_MET, "outside_the_transcript")
    return None


def _open(scores: Scores) -> tuple[str, ...]:
    """Name what nobody looked at when REVEL answers alone."""
    return SPLICING if scores.spliceai is None else ()


def _at_an_edge(book: Rulebook, row: Loss) -> bool:
    """Say whether a change stands beside an intron, where it can change the cut."""
    return row.edge is not None and book.limits["bp4.exon_edge"].holds(row.edge)


def pp3(book: Rulebook, losses: Iterable[Loss], scores: Scores) -> Answer:
    """PP3: REVEL or SpliceAI says that the change does harm.

    A high score of one of them is enough. Two high scores still give one point.
    """
    kind, reason = transcript.one_kind(list(losses))
    if answer := _no_question("PP3", kind, reason):
        return answer
    splice, revel = scores.spliceai, scores.revel
    if splice is not None and book.limits["pp3.spliceai"].holds(splice):
        facts = scores.facts("spliceai")
        return Answer("PP3", MET, "spliceai_is_high", "supporting", facts)
    if kind == transcript.MISSENSE:
        facts = scores.facts("revel", "spliceai")
        if revel is None:
            return Answer("PP3", CANNOT_TELL, "no_revel", evidence=facts)
        if scores.gene in book.weak_revel:
            return Answer("PP3", CANNOT_TELL, WEAK, evidence=facts)
        if book.limits["pp3.revel"].holds(revel):
            return Answer("PP3", MET, "revel_is_high", "supporting", facts)
        return Answer("PP3", NOT_MET, "revel_is_not_high", None, facts, _open(scores))
    facts = scores.facts("spliceai")
    if kind in NO_SCORE:
        return Answer("PP3", CANNOT_TELL, "no_score_for_this_kind", evidence=facts)
    if splice is None:
        return Answer("PP3", CANNOT_TELL, "no_spliceai", evidence=facts)
    return Answer("PP3", NOT_MET, "spliceai_is_not_high", evidence=facts)


def bp4(book: Rulebook, losses: Iterable[Loss], scores: Scores) -> Answer:
    """BP4: the score of this kind of change says that it does no harm.

    SpliceAI can stop BP4 for each kind. For another amino acid REVEL must be low.
    """
    rows = list(losses)
    kind, reason = transcript.one_kind(rows)
    if answer := _no_question("BP4", kind, reason):
        return answer
    splice, revel = scores.spliceai, scores.revel
    if splice is not None and not book.limits["bp4.spliceai"].holds(splice):
        facts = scores.facts("spliceai")
        return Answer("BP4", NOT_MET, "spliceai_is_not_low", evidence=facts)
    if kind == transcript.MISSENSE:
        facts = scores.facts("revel", "spliceai")
        if revel is None:
            return Answer("BP4", CANNOT_TELL, "no_revel", evidence=facts)
        if scores.gene in book.weak_revel:
            return Answer("BP4", CANNOT_TELL, WEAK, evidence=facts)
        if book.limits["bp4.revel"].holds(revel):
            if splice is None and any(_at_an_edge(book, row) for row in rows):
                reason = "no_spliceai_at_the_edge_of_an_exon"
                return Answer("BP4", CANNOT_TELL, reason, evidence=facts)
            return Answer(
                "BP4", MET, "revel_is_low", "supporting", facts, _open(scores)
            )
        return Answer("BP4", NOT_MET, "revel_is_not_low", evidence=facts)
    facts = scores.facts("spliceai")
    if kind in NO_SCORE:
        return Answer("BP4", CANNOT_TELL, "no_score_for_this_kind", evidence=facts)
    if splice is None:
        return Answer("BP4", CANNOT_TELL, "no_spliceai", evidence=facts)
    return Answer("BP4", MET, "spliceai_is_low", "supporting", facts)


def _far_from_exons(book: Rulebook, row: Loss) -> bool:
    """Say whether a place in an intron is far enough from both exons."""
    if row.after_exon is None or row.before_exon is None:
        raise ValueError("a change in an intron has two distances")
    return book.limits["bp7.after_exon"].holds(row.after_exon) and book.limits[
        "bp7.before_exon"
    ].holds(row.before_exon)


def bp7(book: Rulebook, losses: Iterable[Loss], scores: Scores) -> Answer:
    """BP7: a silent change with BP4, at a place that is not conserved."""
    rows = list(losses)
    kind, reason = transcript.one_kind(rows)
    if kind == transcript.NOT_CLEAR:
        return Answer("BP7", CANNOT_TELL, reason)
    if kind not in SILENT:
        return Answer("BP7", NOT_MET, "not_a_silent_change")
    if any(row.moves for row in rows):
        return Answer("BP7", NOT_MET, "silent_and_letters_came_or_went")
    if kind == transcript.INTRON and not all(
        _far_from_exons(book, row) for row in rows
    ):
        return Answer("BP7", NOT_MET, "too_near_to_an_exon")
    first = bp4(book, rows, scores)
    if first.state != MET:
        return Answer("BP7", first.state, first.reason, evidence=first.evidence)
    facts = scores.facts("spliceai", "phylop")
    if scores.phylop is None:
        return Answer("BP7", CANNOT_TELL, "conservation_not_known", evidence=facts)
    if not book.limits["bp7.phylop"].holds(scores.phylop):
        return Answer("BP7", NOT_MET, "conserved", evidence=facts)
    return Answer("BP7", MET, "silent_and_not_conserved", "supporting", facts)


def one_amino_acid(rule: str, losses: Iterable[Loss]) -> tuple[int, str, str] | Answer:
    """Give the one amino acid that is another one, or the answer without it."""
    rows = list(losses)
    kind, reason = transcript.one_kind(rows)
    if kind == transcript.NOT_CLEAR:
        return Answer(rule, CANNOT_TELL, reason)
    if kind != transcript.MISSENSE:
        return Answer(rule, NOT_MET, "no_other_amino_acid")
    found = {amino_acid for row in rows for amino_acid in row.amino_acids}
    if len(found) != 1:
        return Answer(rule, NOT_MET, "more_than_one_amino_acid")
    return found.pop()


def pp2(
    book: Rulebook,
    losses: Iterable[Loss],
    disease: Disease,
    known: KnownChanges,
    constraint: Evidence | None,
) -> Answer:
    """PP2: one other amino acid, in a gene where people have few and few are harmless.

    Args:
        book: The rules file.
        losses: What the change does to the protein.
        disease: The proven disease of the gene.
        known: The harmful changes of the gene.
        constraint: The missense Z score of gnomAD. None when the table has none.
    """
    found = one_amino_acid("PP2", losses)
    if isinstance(found, Answer):
        return found
    if constraint is None:
        return Answer("PP2", CANNOT_TELL, "no_missense_z")
    facts = (constraint, known.fact())
    if not book.limits["pp2.missense_z"].holds(float(constraint.value)):
        return Answer("PP2", NOT_MET, "gene_permits_missense", evidence=facts)
    if not disease.proven:
        return Answer("PP2", CANNOT_TELL, "no_proven_link_with_a_disease")
    if not book.limits["pp2.missense_changes"].holds(known.missense):
        return Answer("PP2", CANNOT_TELL, "missense_as_a_cause_not_known", None, facts)
    if not book.limits["pp2.missense_share"].holds(known.missense / known.all):
        return Answer("PP2", NOT_MET, "missense_is_a_rare_cause", evidence=facts)
    return Answer(
        "PP2",
        MET,
        "missense_is_a_common_cause",
        "supporting",
        facts,
        ("constraint_of_the_region",),
    )


def bp1(
    book: Rulebook,
    losses: Iterable[Loss],
    disease: Disease,
    known: KnownChanges,
    scores: Scores,
) -> Answer:
    """BP1: one other amino acid, in a gene where nearly each harmful change cuts.

    The place must have low conservation, and the change must not touch the cut of the
    RNA.
    """
    found = one_amino_acid("BP1", losses)
    if isinstance(found, Answer):
        return found
    if not disease.proven:
        return Answer("BP1", CANNOT_TELL, "no_proven_link_with_a_disease")
    facts = (known.fact(), *scores.facts("phylop", "spliceai"))
    if not book.limits["bp1.changes"].holds(known.all):
        return Answer("BP1", CANNOT_TELL, "too_few_harmful_changes", None, facts)
    if not book.limits["bp1.null_share"].holds(known.null / known.all):
        return Answer("BP1", NOT_MET, "cut_is_not_the_main_cause", evidence=facts)
    for score, limit, other in (
        (scores.phylop, "bp7.phylop", "conserved"),
        (scores.spliceai, "bp4.spliceai", "spliceai_is_not_low"),
    ):
        if score is not None and not book.limits[limit].holds(score):
            return Answer("BP1", NOT_MET, other, evidence=facts)
    if scores.phylop is None or scores.spliceai is None:
        return Answer("BP1", CANNOT_TELL, "a_score_is_absent", evidence=facts)
    return Answer(
        "BP1",
        MET,
        "cut_is_the_main_cause",
        "supporting",
        facts,
        ("conservation_of_the_region",),
    )
