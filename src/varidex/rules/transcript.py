# SPDX-License-Identifier: Apache-2.0
"""What one change does to the protein of one transcript.

The program builds the messenger RNA with and without the change, and reads both. So it
knows where the new stop stands, and it does not depend on a name such as `p.Arg97fs`.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import pairwise, product

STOPS = frozenset({"TAA", "TAG", "TGA"})
# The amino acid of each codon, in the order T, C, A, G of its letters.
AMINO_ACIDS = dict(
    zip(
        ("".join(codon) for codon in product("TCAG", repeat=3)),
        "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG",
        strict=True,
    )
)
OTHER_STRAND = str.maketrans("ACGTN", "TGCAN")
STOP_GAINED = "stop_gained"
FRAMESHIFT = "frameshift"
SPLICE = "splice"
START_LOST = "start_lost"
STOP_LOST = "stop_lost"
IN_FRAME = "in_frame"
MISSENSE = "missense"
SYNONYMOUS = "synonymous"
INTRON = "intron"
UTR = "utr"
OUTSIDE = "outside"
NOT_CLEAR = "not_clear"
# A site has two letters in the intron at each end of an exon: GT and AG.
SITE = 2

# Gives the letters of the reference from one place to another, both included.
Letters = Callable[[int, int], str]


@dataclass(frozen=True)
class Transcript:
    """One coding transcript.

    Attributes:
        name: Name at Ensembl.
        plus: The gene reads in the direction of the reference.
        exons: First and last place of each exon, in the order of the reference.
        coding_first: Lowest place of the coding part.
        coding_last: Highest place of the coding part. The stop is inside.
    """

    name: str
    plus: bool
    exons: tuple[tuple[int, int], ...]
    coding_first: int
    coding_last: int


@dataclass(frozen=True)
class Loss:
    """What a change does to the protein. A value that is not known is None.

    Attributes:
        kind: One of the words above.
        reason: Why the kind is `not_clear`.
        decays: The cell breaks the RNA down before it makes the protein.
        new_stop: Number of the amino acid that is now a stop. None for a splice site.
        early_stop: Place of the new stop in the first exon. None in a later exon.
        share: Share of the protein that is lost or wrong.
        next_start: Number of the next amino acid that can start the protein. After a
            new stop it is the next one behind that stop.
        start_share: Share of the protein before that next start.
        length_change: Number of amino acids more or less, in the same frame. A splice
            site has it only when the rest of the protein stays the same.
        letter_change: The site lost a T or a C at the second letter: `T>C`, `C>T`.
        stops: False if the RNA has no stop at all.
        amino_acids: Each amino acid that is now another one: its number, the old one
            and the new one.
        after_exon: Letters from the exon before it, in the order of the gene. The
            first letter of the intron has 1.
        before_exon: Letters to the next exon. The last letter of the intron has 1.
        edge: For another amino acid, the place in the exon from the nearer edge that
            has an intron. The first and the last letter have 1. None with no intron.
        moves: The protein is the same, and letters of the RNA came or went.
    """

    kind: str
    reason: str = ""
    decays: bool | None = None
    new_stop: int | None = None
    early_stop: int | None = None
    share: float | None = None
    next_start: int | None = None
    start_share: float | None = None
    length_change: int | None = None
    letter_change: str = ""
    stops: bool = True
    amino_acids: tuple[tuple[int, str, str], ...] = ()
    after_exon: int | None = None
    before_exon: int | None = None
    edge: int | None = None
    moves: bool = False


@dataclass(frozen=True)
class _Edit:
    """One way to write a change: the places that go, and the letters that come.

    An insertion has `last` = `first` - 1. It stands before the place `first`.
    """

    first: int
    last: int
    letters: str


@dataclass(frozen=True)
class _Rna:
    """The exons in reading order, and the place of the first coding letter."""

    exons: tuple[str, ...]
    start: int

    @property
    def text(self) -> str:
        """Join the exons."""
        return "".join(self.exons)

    @property
    def last_junction(self) -> int:
        """Return the number of letters before the last exon."""
        return sum(len(exon) for exon in self.exons[:-1])

    def stop(self) -> int | None:
        """Return the place of the first stop in the frame of the start."""
        text = self.text
        for place in range(self.start, len(text) - 2, 3):
            if text[place : place + 3] in STOPS:
                return place
        return None

    def next_start(self, after: int = 0) -> int | None:
        """Return the number of the next ATG of the frame, before the stop.

        Args:
            after: Number of coding letters that come before the place to look at.
        """
        text, stop = self.text, self.stop()
        first = self.start + max(3, after - after % 3)
        for place in range(first, stop or len(text) - 2, 3):
            if text[place : place + 3] == "ATG":
                return (place - self.start) // 3 + 1
        return None

    def start_share(self, after: int = 0) -> float | None:
        """Return the share of the protein that stands before the next start."""
        number, stop = self.next_start(after), self.stop()
        if number is None or stop is None:
            return None
        return 3 * (number - 1) / (stop - self.start)


def edits(pos: int, ref: str, alt: str, letters: Letters) -> list[_Edit]:
    """Return each way to write the same change.

    A deletion inside a run of equal letters can stand at several places. The reader
    keeps the left one, and ClinVar the right one. All give the same sequence.
    """
    while ref and alt and ref[0] == alt[0]:
        pos, ref, alt = pos + 1, ref[1:], alt[1:]
    while ref and alt and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    first, last = pos, pos + len(ref) - 1
    found = [_Edit(first, last, alt)]
    if ref and alt:
        return found
    text = ref or alt
    while letters(last + 1, last + 1) == text[0]:
        text = text[1:] + text[0]
        first, last = first + 1, last + 1
        found.append(_Edit(first, last, "" if ref else text))
    return found


def _rna(transcript: Transcript, letters: Letters, edit: _Edit | None) -> _Rna:
    """Build the RNA. An edit must lie inside one exon, and not before the start."""
    exons, before = [], 0
    for first, last in transcript.exons:
        text = letters(first, last)
        if edit and first <= edit.first and edit.last <= last:
            cut = edit.first - first
            text = text[:cut] + edit.letters + text[edit.last - first + 1 :]
        exons.append(text)
    if transcript.plus:
        for first, last in transcript.exons:
            before += max(0, min(last, transcript.coding_first - 1) - first + 1)
        return _Rna(tuple(exons), before)
    for first, last in transcript.exons:
        before += max(0, last - max(first, transcript.coding_last + 1) + 1)
    turned = tuple(exon[::-1].translate(OTHER_STRAND) for exon in reversed(exons))
    return _Rna(turned, before)


def _regular(transcript: Transcript, rna: _Rna) -> bool:
    """Say whether the coding part starts with ATG and ends at its first stop."""
    coding = sum(
        max(0, min(last, transcript.coding_last) - max(first, transcript.coding_first))
        + (first <= transcript.coding_last and last >= transcript.coding_first)
        for first, last in transcript.exons
    )
    return (
        rna.text[rna.start : rna.start + 3] == "ATG"
        and rna.stop() == rna.start + coding - 3
    )


def _coding_letters(rna: _Rna) -> int:
    """Count the letters from the start to the stop, without the stop."""
    stop = rna.stop()
    if stop is None:
        raise ValueError("a regular transcript has a stop")
    return stop - rna.start


def _decays(rna: _Rna, stop: int, escape: int) -> bool:
    """Say whether a stop stands far enough before the last junction."""
    return rna.last_junction - stop > escape


def _same_amino_acid(old: str, new: str) -> bool:
    """Compare two codons. One with an N is the same only as itself."""
    return old == new or AMINO_ACIDS.get(old, "?") == AMINO_ACIDS.get(new, "")


def _truncated(kind: str, old: _Rna, new: _Rna, escape: int) -> Loss:
    """Describe a protein that ends early or goes on with wrong amino acids."""
    stop, usual = new.stop(), _coding_letters(old)
    before = old.text[old.start : old.start + usual]
    after = new.text[new.start :]
    same = 0
    while same < usual and _same_amino_acid(
        before[same : same + 3], after[same : same + 3]
    ):
        same += 3
    if same == usual and kind == FRAMESHIFT:
        # Only the stop itself changed.
        if stop is not None and stop - new.start == usual:
            return Loss(SYNONYMOUS)
        return _longer(new, usual)
    if stop is None:
        return Loss(kind, stops=False)
    return Loss(
        kind,
        decays=_decays(new, stop, escape),
        new_stop=(stop - new.start) // 3 + 1,
        early_stop=stop + 1 if stop < len(new.exons[0]) else None,
        share=1 - same / usual,
        next_start=old.next_start(stop - new.start),
        start_share=old.start_share(stop - new.start),
    )


def _longer(new: _Rna, usual: int) -> Loss:
    """Describe a protein that goes on after its usual stop."""
    stop = new.stop()
    more = None if stop is None else (stop - new.start - usual) // 3
    return Loss(STOP_LOST, length_change=more, stops=stop is not None)


def _other_letters(old: _Rna, new: _Rna, usual: int) -> Loss:
    """Describe a protein of the same length: which amino acids are others."""
    found = []
    for at in range(0, usual, 3):
        before = old.text[old.start + at : old.start + at + 3]
        after = new.text[new.start + at : new.start + at + 3]
        if _same_amino_acid(before, after):
            continue
        if before not in AMINO_ACIDS or after not in AMINO_ACIDS:
            return Loss(NOT_CLEAR, "letter_that_is_not_known")
        found.append((at // 3 + 1, AMINO_ACIDS[before], AMINO_ACIDS[after]))
    return Loss(MISSENSE, amino_acids=tuple(found)) if found else Loss(SYNONYMOUS)


def _in_exon(old: _Rna, new: _Rna, escape: int) -> Loss:
    """Describe an edit of the coding part, inside one exon."""
    starts = new.text[new.start : new.start + 3] == "ATG"
    if not starts and new.text.endswith(old.text[old.start :]):
        # The edit touches the start, and the same letters stand there again.
        return Loss(SYNONYMOUS)
    if not starts:
        number, share = old.next_start(), old.start_share()
        return Loss(START_LOST, next_start=number, start_share=share)
    change = len(new.text) - len(old.text)
    if change % 3:
        return _truncated(FRAMESHIFT, old, new, escape)
    stop, usual = new.stop(), _coding_letters(old)
    if stop is None:
        return _longer(new, usual)
    # The stop can be a new one. The length of the protein then gives the kind.
    length, expected = stop - new.start, usual + change
    if length > max(usual, expected):
        return _longer(new, usual)
    if length < expected:
        before = _decays(old, old.start + usual, escape)
        if length < usual or (_decays(new, stop, escape) and not before):
            return _truncated(STOP_GAINED, old, new, escape)
    if length != usual:
        return Loss(IN_FRAME, length_change=(length - usual) // 3)
    return _other_letters(old, new, usual)


def _skipped(
    transcript: Transcript, old: _Rna, place: int, letter_change: str, escape: int
) -> Loss:
    """Describe the protein when the RNA goes without one exon."""
    first, last = transcript.exons[place]
    if place in {0, len(transcript.exons) - 1}:
        return Loss(NOT_CLEAR, "site_of_the_first_or_last_exon")
    if last < transcript.coding_first or first > transcript.coding_last:
        return Loss(NOT_CLEAR, "site_of_an_exon_with_no_coding_part")
    if first <= transcript.coding_first or last >= transcript.coding_last:
        return Loss(NOT_CLEAR, "site_of_the_exon_with_the_start_or_the_stop")
    order = place if transcript.plus else len(transcript.exons) - 1 - place
    new = _Rna(old.exons[:order] + old.exons[order + 1 :], old.start)
    lost = last - first + 1
    usual = _coding_letters(old)
    if lost % 3 == 0 and new.stop() == old.start + usual - lost:
        return Loss(
            SPLICE,
            decays=False,
            share=lost / usual,
            length_change=-lost // 3,
            letter_change=letter_change,
        )
    found = _truncated(SPLICE, old, new, escape)
    return Loss(
        SPLICE,
        decays=found.decays,
        share=found.share,
        letter_change=letter_change,
        stops=found.stops,
    )


def _letter_change(
    transcript: Transcript, edit: _Edit, place: int, letters: Letters
) -> str:
    """Name a change of the second letter of a donor site, as the gene reads it."""
    first, last = transcript.exons[place]
    second = last + SITE if transcript.plus else first - SITE
    if (edit.first, edit.last, len(edit.letters)) != (second, second, 1):
        return ""
    pair = letters(second, second) + edit.letters
    pair = pair if transcript.plus else pair.translate(OTHER_STRAND)
    return f"{pair[0]}>{pair[1]}"


def _beside(transcript: Transcript, low: int, high: int) -> Loss:
    """Describe a change that touches no exon and no site.

    An insertion stands between `low` and `high`. The nearer letter gives the distance.
    """
    for (_, last), (first, _) in pairwise(transcript.exons):
        if last < low and high < first:
            after, before = low - last, first - high
            if not transcript.plus:
                after, before = before, after
            return Loss(INTRON, after_exon=after, before_exon=before)
    return Loss(OUTSIDE)


def _too_wide(transcript: Transcript, edit: _Edit) -> Loss | None:
    """Refuse a change that is too wide to describe, or give None.

    The model knows the loss of one exon, and the exact letters inside one exon. It does
    not know where the RNA starts, ends or joins after a wider loss. Without an intron,
    two exons can stand together and lose nothing. An insertion has no letter of the
    reference, so it is never too wide.
    """
    if edit.last < edit.first:
        return None
    start, end = transcript.exons[0][0], transcript.exons[-1][1]
    if edit.first < start <= edit.last or edit.first <= end < edit.last:
        return Loss(NOT_CLEAR, "over_the_end_of_the_transcript")
    touched = [
        first
        for first, last in transcript.exons
        if edit.first <= last and edit.last >= first
    ]
    if len(touched) > 1:
        return Loss(NOT_CLEAR, "more_than_one_exon")
    for (_, last), (first, _) in pairwise(transcript.exons):
        # In an intron of one letter, a site would go over into the exon.
        donor, acceptor = min(last + SITE, first - 1), max(first - SITE, last + 1)
        if edit.first <= donor and acceptor <= edit.last:
            return Loss(NOT_CLEAR, "both_sites_of_one_intron")
    return None


def _one(
    transcript: Transcript, old: _Rna, edit: _Edit, letters: Letters, escape: int
) -> Loss:
    """Describe one way to write the change."""
    wide = _too_wide(transcript, edit)
    if wide:
        return wide
    low, high = min(edit.first, edit.last), max(edit.first, edit.last)
    insertion = edit.last < edit.first
    for place, (first, last) in enumerate(transcript.exons):
        inner = place < len(transcript.exons) - 1
        if insertion and ((edit.first == first and place) or (low == last and inner)):
            return Loss(NOT_CLEAR, "insertion_at_the_edge_of_an_exon")
        if first <= edit.first and edit.last <= last and first <= high and low <= last:
            before = edit.last < transcript.coding_first
            if before or edit.first > transcript.coding_last:
                return Loss(UTR)
            new = _rna(transcript, letters, edit)
            found = _in_exon(old, new, escape)
            if found.kind == SYNONYMOUS:
                return replace(found, moves=len(new.text) != len(old.text))
            if found.kind != MISSENSE:
                return found
            edges = [low - first + 1] if place else []
            edges += [last - high + 1] if inner else []
            return replace(found, edge=min(edges, default=None))
        sites = []
        if place:
            sites.append((first - SITE, first - 1))
        if inner:
            sites.append((last + 1, last + SITE))
        for left, right in sites:
            # An insertion breaks a site only between its two letters.
            hit = low == left if insertion else low <= right and high >= left
            if hit:
                if low <= first and high >= last:
                    return Loss(NOT_CLEAR, "a_whole_exon")
                change = _letter_change(transcript, edit, place, letters)
                return _skipped(transcript, old, place, change, escape)
    return _beside(transcript, low, high)


class Model:
    """One transcript with its RNA, for many changes."""

    def __init__(self, transcript: Transcript, letters: Letters, escape: int) -> None:
        """Build the RNA without a change.

        Args:
            transcript: The transcript.
            letters: Gives the letters of the reference.
            escape: Number of letters before the last junction where a stop is no
                reason for the cell to break the RNA down.
        """
        self.transcript = transcript
        self._letters, self._escape = letters, escape
        self._old = _rna(transcript, letters, None)
        self._usual = _regular(transcript, self._old)

    def losses(self, pos: int, ref: str, alt: str) -> list[Loss]:
        """Describe a change at each place where it can stand.

        Args:
            pos: Position of the change.
            ref: Letters of the reference.
            alt: Letters of the changed form.

        Returns:
            One row for each different answer. A rule must hold for all of them.
        """
        if not self._usual:
            return [Loss(NOT_CLEAR, "transcript_with_no_usual_start_or_stop")]
        found = [
            _one(self.transcript, self._old, edit, self._letters, self._escape)
            for edit in edits(pos, ref, alt, self._letters)
        ]
        return list(dict.fromkeys(found))


def losses(
    transcript: Transcript,
    pos: int,
    ref: str,
    alt: str,
    letters: Letters,
    escape: int,
) -> list[Loss]:
    """Describe one change of one transcript. `Model` has the words."""
    return Model(transcript, letters, escape).losses(pos, ref, alt)


def one_kind(rows: list[Loss]) -> tuple[str, str]:
    """Give the one kind of a change, or `not_clear` and the reason."""
    for row in rows:
        if row.kind == NOT_CLEAR:
            return NOT_CLEAR, row.reason
    kinds = {row.kind for row in rows}
    if len(kinds) > 1:
        return NOT_CLEAR, "two_effects_possible"
    return (kinds.pop() if kinds else OUTSIDE), ""
