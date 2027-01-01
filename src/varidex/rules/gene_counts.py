# SPDX-License-Identifier: Apache-2.0
"""Count what ClinVar knows about a gene, without the record of the tested change."""

from collections.abc import Iterable

from varidex.rules import known, transcript
from varidex.rules.known import Judged, Other
from varidex.rules.protein import KnownChanges
from varidex.rules.rulebook import Rulebook
from varidex.rules.transcript import Transcript

# The first amino acid is the start itself. PS1 counts its records.
AFTER_THE_START = 2
IN_THE_PROTEIN = frozenset({transcript.MISSENSE, transcript.IN_FRAME})


def first_place(name: str) -> int:
    """Give the first letter that a change touches. The name is `chrom-pos-ref-alt`."""
    _, pos, ref, alt = name.split("-")
    return int(pos) + (len(ref) != len(alt) and ref[0] == alt[0])


def nearest_exon(model: Transcript, place: int) -> int:
    """Give the exon that holds a place, or the one that is nearest to it."""

    def far(number: int) -> int:
        first, last = model.exons[number]
        return max(first - place, place - last, 0)

    return min(range(len(model.exons)), key=far)


def amino_acid(model: Transcript, place: int) -> int | None:
    """Give the number of the amino acid at a place, or None outside the coding part."""
    if not model.coding_first <= place <= model.coding_last:
        return None
    before, inside = 0, False
    for first, last in model.exons:
        first, last = max(first, model.coding_first), min(last, model.coding_last)
        inside = inside or first <= place <= last
        if model.plus:
            before += max(0, min(last, place - 1) - first + 1)
        else:
            before += max(0, last - max(first, place + 1) + 1)
    return before // 3 + 1 if inside else None


def _only(row: Other, kinds: frozenset[str]) -> bool:
    """Say whether each way to write a change has one of these kinds."""
    return bool(row.losses) and all(loss.kind in kinds for loss in row.losses)


def _before_next_start(model: Transcript, tested: Judged, rows: list[Other]) -> int:
    """Count the records between the lost start and the next one."""
    ends = [loss.next_start for loss in tested.losses]
    count = 0
    for row in rows:
        number = amino_acid(model, first_place(row.name))
        if number is None or number < AFTER_THE_START:
            continue
        count += all(end is None or number < end for end in ends)
    return count


def known_changes(
    book: Rulebook,
    version: str,
    model: Transcript,
    tested: Judged,
    others: Iterable[Other],
) -> KnownChanges:
    """Count the harmful changes of a gene for PVS1, PP2 and BP1.

    Args:
        book: The rules file.
        version: Date of ClinVar.
        model: The transcript.
        tested: The change to judge. Its own records leave first.
        others: The records of ClinVar in the transcript.
    """
    rows = known.harmful(book, tested, others)
    sure = [row for row in rows if row.sure]
    null = [
        row
        for row in sure
        if row.losses and all(loss.decays is True for loss in row.losses)
    ]
    missense = [
        row
        for row in known.by_amino_acid(book, sure)
        if _only(row, frozenset({transcript.MISSENSE}))
    ]
    before = in_exon = None
    if any(loss.kind == transcript.START_LOST for loss in tested.losses):
        before = _before_next_start(model, tested, rows)
    if any(loss.kind == transcript.SPLICE for loss in tested.losses):
        lost = nearest_exon(model, first_place(tested.name))
        in_exon = sum(
            _only(row, IN_THE_PROTEIN)
            and nearest_exon(model, first_place(row.name)) == lost
            for row in known.by_amino_acid(book, rows)
        )
    return KnownChanges(
        version=version,
        null=len(null),
        missense=len(missense),
        all=len(sure),
        exons=len({nearest_exon(model, first_place(row.name)) for row in null}),
        one_exon=len(model.exons) == 1,
        before_next_start=before,
        in_the_exon=in_exon,
    )
