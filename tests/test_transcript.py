# SPDX-License-Identifier: Apache-2.0
"""What a change does to the protein of a made-up gene, on both strands."""

from dataclasses import replace

import pytest

from varidex.rules import transcript as model
from varidex.rules.transcript import Loss, Transcript

ESCAPE = 50
PAD = "C" * 10
# 5 letters before the start, then ATG and 10 amino acids.
ONE = "CCCCC" + "ATG" + "GCA" * 10
# 20 amino acids, and a stop in the frame that one lost letter opens.
TWO = "GCA" * 10 + "CTA" + "GCA" * 9
# 40 letters, so the frame breaks when the exon is absent.
THREE = "GCA" * 13 + "G"
# 20 amino acids, a second ATG, 5 amino acids, the stop, and two later stops.
FOUR = "CA" + "GCA" * 20 + "ATG" + "GCA" * 5 + "TAA" + "GCATGAGTAGCC"
INTRON = "GT" + "C" * 20 + "AG"
GENE = PAD + INTRON.join([ONE, TWO, THREE, FOUR]) + PAD
SWAP = str.maketrans("ACGT", "TGCA")
USUAL = 213


def places() -> dict[str, int]:
    """Give the place of the first letter of each exon."""
    found, place = {}, len(PAD) + 1
    for name, exon in zip("1234", (ONE, TWO, THREE, FOUR), strict=True):
        found[name] = place
        place += len(exon) + len(INTRON)
    return found


AT = places()
START = AT["1"] + 5
STOP = AT["4"] + 2 + 60 + 3 + 15


def made_up(gene: str = GENE) -> tuple[Transcript, str]:
    """Give the gene on the plus strand."""
    sizes = zip("1234", (ONE, TWO, THREE, FOUR), strict=True)
    exons = tuple((AT[name], AT[name] + len(exon) - 1) for name, exon in sizes)
    return Transcript("T1", True, exons, START, STOP + 2), gene


def both(place: int, ref: str, alt: str, gene: str = GENE) -> list[Loss]:
    """Ask for the change on the plus strand, and for its mirror on the other."""
    row, text = made_up(gene)
    assert text[place - 1 : place - 1 + len(ref)] == ref
    answers = model.losses(row, place, ref, alt, reader(text), ESCAPE)
    size = len(text)
    turned = text[::-1].translate(SWAP)
    exons = tuple(
        (size + 1 - last, size + 1 - first) for first, last in reversed(row.exons)
    )
    mirror = Transcript(
        "T2", False, exons, size + 1 - row.coding_last, size + 1 - row.coding_first
    )
    # The mirror of a left place is a right place. The reader gives the left one.
    place = size + 2 - place - len(ref)
    ref, alt = ref[::-1].translate(SWAP), alt[::-1].translate(SWAP)
    while not (ref and alt) and turned[place - 2] == (ref or alt)[-1]:
        place -= 1
        ref = ref and ref[-1] + ref[:-1]
        alt = alt and alt[-1] + alt[:-1]
    other = model.losses(mirror, place, ref, alt, reader(turned), ESCAPE)
    assert set(other) == set(answers)
    return answers


def reader(text: str) -> model.Letters:
    """Read a made-up chromosome."""
    return lambda first, last: text[first - 1 : last]


def only(place: int, ref: str, alt: str, gene: str = GENE) -> Loss:
    """Give the one answer."""
    (answer,) = both(place, ref, alt, gene)
    return answer


def test_words_of_the_kinds() -> None:
    """A reason and a list of the tools show these words, so they stay."""
    words = (model.SPLICE, model.UTR, model.OUTSIDE)
    assert words == ("splice", "utr", "outside")


def test_other_amino_acid() -> None:
    """Each amino acid that is another one has its number, the old and the new one."""
    found = only(START + 4, "C", "G")
    assert found.kind == model.MISSENSE
    assert found.amino_acids == ((2, "A", "G"),)
    # The change lies in two codons: GCA GCA becomes GCT CCA.
    found = only(START + 5, "AG", "TC")
    assert found.amino_acids == ((3, "A", "P"),)
    found = only(START + 4, "CAG", "GAC")
    assert found.amino_acids == ((2, "A", "G"), (3, "A", "P"))


def missense_edges(place: int) -> set[int | None]:
    """Give the distance to an intron for each change of one letter at a place."""
    old = GENE[place - 1]
    rows = [only(place, old, new) for new in "ACGT" if new != old]
    return {row.edge for row in rows if row.kind == model.MISSENSE}


@pytest.mark.parametrize("name", ["2", "3"])
def test_edge_beside_an_intron(name: str) -> None:
    """An inner exon has two edges. Its first and its last letter have 1."""
    first = AT[name]
    last = first + len({"2": TWO, "3": THREE}[name]) - 1
    seen = set()
    for step in range(5):
        for place in (first + step, last - step):
            edges = missense_edges(place)
            assert edges <= {step + 1}
            seen |= {(place < first + 5, edge) for edge in edges}
    # Both ends have a change at the last counted letter or nearer, and one after it.
    for front in (True, False):
        found = {edge for side, edge in seen if side is front and edge is not None}
        assert min(found) <= 3 < max(found)


def test_edge_with_no_intron() -> None:
    """The outer edge of the first and of the last exon does not count."""
    assert missense_edges(START + 4) == {len(ONE) - 9}
    assert missense_edges(STOP - 2) == {STOP - 2 - AT["4"] + 1}
    alone = Transcript("T3", True, ((1, 12),), 1, 12)
    (row,) = model.losses(alone, 5, "C", "G", reader("ATGGCAGCATAA"), ESCAPE)
    assert (row.kind, row.edge) == (model.MISSENSE, None)


def test_edge_of_several_letters() -> None:
    """The nearest of the changed letters counts."""
    place = START + 4
    assert only(place, "CAG", "GAC").edge == only(place + 2, "G", "C").edge


def test_same_amino_acid() -> None:
    """Another codon for the same amino acid, and another stop."""
    assert only(START + 5, "A", "G") == Loss(model.SYNONYMOUS)
    assert only(STOP + 2, "A", "G") == Loss(model.SYNONYMOUS)


def test_letter_not_known() -> None:
    """A codon with an N has no amino acid, so the change has no answer."""
    gene = GENE.replace("CTAGCA", "CTANCA", 1)
    place = AT["2"] + 33
    assert only(place, "N", "G", gene).kind == model.NOT_CLEAR
    # The N stands in another codon: no matter.
    assert only(START + 4, "C", "G", gene).kind == model.MISSENSE


def test_early_stop() -> None:
    """A stop in exon 2 stands far before the last junction."""
    answer = only(AT["2"], "GCA", "TAA")
    assert (answer.kind, answer.decays) == (model.STOP_GAINED, True)
    assert answer.new_stop == 12
    assert answer.share == pytest.approx(1 - 33 / USUAL)
    # The next ATG is number 11 + 20 + 13 + 1 + 20 + 1.
    assert answer.next_start == 66
    assert answer.start_share == pytest.approx(65 * 3 / USUAL)
    assert answer.early_stop is None


def test_start_before_the_early_stop() -> None:
    """Only an ATG behind the stop can start the protein again."""
    gene = GENE[: START + 5] + "ATG" + GENE[START + 8 :]
    answer = only(START + 12, "GCA", "TAA", gene)
    assert (answer.new_stop, answer.next_start) == (5, 66)


def test_place_in_the_first_exon() -> None:
    """The place of the stop counts from the start of the exon, not of the protein."""
    answer = only(START + 3, "GCA", "TAA")
    assert answer.early_stop == 5 + 3 + 1


@pytest.mark.parametrize(("codon", "decays"), [(4, True), (5, False)])
def test_edge_of_decay(codon: int, decays: bool) -> None:
    """A stop more than 50 letters before the last junction breaks the RNA."""
    # Exon 3 has 40 letters. Codon 17 of exon 2 starts 12 letters before its end.
    place = AT["2"] + 3 * (12 + codon)
    answer = only(place, "GCA", "TAA")
    assert answer.decays is decays


def test_exact_edge_of_decay() -> None:
    """50 letters before the junction is not more than 50."""
    row, text = made_up()
    place = AT["2"] + 48
    far = [
        model.losses(row, place, "GCA", "TAA", reader(text), edge)[0].decays
        for edge in (51, 52)
    ]
    assert far == [True, False]


def test_frameshift() -> None:
    """One lost letter opens a stop later in the same exon."""
    (answer,) = both(AT["2"] + 27, "G", "")
    assert (answer.kind, answer.decays) == (model.FRAMESHIFT, True)
    assert answer.new_stop == 22
    assert answer.share == pytest.approx(1 - 60 / USUAL)


def test_start_lost() -> None:
    """The next start is the ATG of the last exon."""
    answer = only(START, "A", "G")
    assert (answer.kind, answer.next_start) == (model.START_LOST, 66)
    assert answer.start_share == pytest.approx(65 * 3 / USUAL)
    alone = GENE.replace("GCAATGGCA", "GCAACGGCA")
    assert only(START, "A", "G", alone) == Loss(model.START_LOST)


def test_stop_lost() -> None:
    """The protein goes on to the next stop, or to the end of the RNA."""
    assert only(STOP, "T", "C") == Loss(model.STOP_LOST, length_change=2)
    # The change removes the stop itself: one amino acid and then the later stop.
    assert only(STOP, "TAA", "") == Loss(model.STOP_LOST, length_change=1)
    gene = GENE.replace("TAAGCATGAG", "TAAGCACGAG")
    assert only(STOP, "T", "C", gene) == Loss(model.STOP_LOST, stops=False)


def test_in_frame() -> None:
    """Three letters that go or come change the length by one."""
    assert only(AT["2"] + 29, "ACT", "") == Loss(model.IN_FRAME, length_change=-1)
    assert only(AT["2"] + 31, "", "GGG") == Loss(model.IN_FRAME, length_change=1)


def test_site_in_frame() -> None:
    """Exon 2 has 60 letters: the protein misses 20 amino acids."""
    answer = only(AT["2"] + 60, "G", "A")
    assert (answer.kind, answer.decays) == (model.SPLICE, False)
    assert answer.length_change == -20
    assert answer.share == pytest.approx(60 / USUAL)


def test_site_out_of_frame() -> None:
    """Exon 3 has 40 letters: the frame breaks."""
    answer = only(AT["3"] - 1, "G", "A")
    assert (answer.kind, answer.decays) == (model.SPLICE, False)
    assert answer.length_change is None
    assert answer.share == pytest.approx(1 - 93 / USUAL)


@pytest.mark.parametrize(
    ("place", "ref", "alt", "name"),
    [
        (AT["2"] + 61, "T", "C", "T>C"),
        (AT["2"] + 61, "T", "A", "T>A"),
        (AT["2"] + 60, "G", "A", ""),
        (AT["3"] - 2, "A", "G", ""),
    ],
)
def test_letter_of_the_site(place: int, ref: str, alt: str, name: str) -> None:
    """Only the second letter of the donor site gets a name."""
    assert only(place, ref, alt).letter_change == name


def test_beside_the_site() -> None:
    """The third letter of the intron is no site."""
    assert only(AT["2"] + 62, "C", "A") == Loss(
        model.INTRON, after_exon=3, before_exon=22
    )
    found = only(AT["3"] - 5, "C", "A")
    assert (found.after_exon, found.before_exon) == (20, 5)


def test_indel_in_an_intron() -> None:
    """The nearest letter gives the distance, on both sides."""
    (found,) = both(AT["2"] + 70, "CCC", "A")
    assert (found.after_exon, found.before_exon) == (11, 12)
    # Between the letters 11 and 12 of an intron of 24 letters.
    (found,) = both(AT["2"] + 71, "", "A")
    assert (found.after_exon, found.before_exon) == (11, 13)


def test_edge_with_two_answers() -> None:
    """A deletion at the edge can hit the exon or the site. Both answers come."""
    # Exon 3 ends with G, and the intron starts with G.
    answers = both(AT["3"] + 39, "G", "")
    assert {answer.kind for answer in answers} == {model.FRAMESHIFT, model.SPLICE}


@pytest.mark.parametrize(
    ("place", "ref", "alt", "reason"),
    [
        (AT["1"] + 38, "G", "A", "site_of_the_first_or_last_exon"),
        (AT["4"] - 1, "G", "A", "site_of_the_first_or_last_exon"),
        (AT["2"], "", "T", "insertion_at_the_edge_of_an_exon"),
        (AT["3"] - 1, GENE[AT["3"] - 2 : AT["3"] + 40], "", "a_whole_exon"),
    ],
)
def test_not_clear(place: int, ref: str, alt: str, reason: str) -> None:
    """The model says what it cannot answer."""
    assert Loss(model.NOT_CLEAR, reason) in both(place, ref, alt)


def test_outside() -> None:
    """Letters before the start move the start and change nothing."""
    assert only(START - 1, "", "TT") == Loss(model.UTR)
    gene = GENE.replace("CCCCCATG", "CCCGCATG")
    assert only(START - 1, "C", "", gene) == Loss(model.UTR)
    assert only(3, "C", "A") == Loss(model.OUTSIDE)
    assert only(AT["4"] + 97, "C", "A") == Loss(model.OUTSIDE)
    assert only(STOP + 5, "A", "C") == Loss(model.UTR)


def test_start_stands_there_again() -> None:
    """A change that touches the start and leaves the same coding letters."""
    gene = GENE.replace("CCCCCATG", "CCCATATG")
    answers = both(START - 2, "AT", "", gene)
    assert {answer.kind for answer in answers} == {model.UTR, model.SYNONYMOUS}
    # An insertion of the same letters.
    answers = both(START, "", "AT")
    assert {answer.kind for answer in answers} == {model.UTR, model.SYNONYMOUS}


def test_unusual_transcript() -> None:
    """A transcript with no ATG, or with a stop inside, gets no answer."""
    reason = "transcript_with_no_usual_start_or_stop"
    for old, new in (("CCATGG", "CCACGG"), ("CTAGCA", "TAAGCA")):
        gene = GENE.replace(old, new, 1)
        assert only(AT["3"] + 4, "C", "G", gene) == Loss(model.NOT_CLEAR, reason)


def test_frameshift_in_the_stop() -> None:
    """The amino acid before the stop stays, with another codon. Only the stop goes."""
    # GCA TAA GCA TGA becomes GCT AAG CAT GAG TAG.
    (answer,) = both(STOP - 1, "A", "")
    assert answer == Loss(model.STOP_LOST, length_change=3)


def test_frameshift_with_the_same_stop() -> None:
    """One letter more in the stop leaves a stop at the same place."""
    assert only(STOP + 2, "", "G") == Loss(model.SYNONYMOUS, moves=True)


def test_frameshift_with_no_stop() -> None:
    """The third frame of the last exon has no stop at all."""
    (answer,) = both(AT["4"] + 62, "AT", "")
    assert answer == Loss(model.FRAMESHIFT, stops=False)


@pytest.mark.parametrize(
    ("first", "last", "place", "reason"),
    [
        (AT["3"] + 1, 0, "2", "site_of_an_exon_with_no_coding_part"),
        (AT["2"] + 3, 0, "2", "site_of_the_exon_with_the_start_or_the_stop"),
        (0, AT["3"] + 20, "3", "site_of_the_exon_with_the_start_or_the_stop"),
        (0, AT["2"] + 20, "3", "site_of_an_exon_with_no_coding_part"),
    ],
)
def test_sites_outside_the_protein(
    first: int, last: int, place: str, reason: str
) -> None:
    """An exon that holds the start, the stop or no coding letter has no answer."""
    row, text = made_up()
    row = replace(
        row, coding_first=first or row.coding_first, coding_last=last or row.coding_last
    )
    letters = list(text)
    # A start and a stop stand where the coding part now begins and ends.
    if first:
        letters[first - 1 : first + 2] = "ATG"
        row = replace(row, coding_last=_first_stop(row, "".join(letters)))
    else:
        letters[last - 3 : last] = "TAA"
    changed = "".join(letters)
    site = AT[place] - 1
    answers = model.losses(row, site, "G", "A", reader(changed), ESCAPE)
    assert answers == [Loss(model.NOT_CLEAR, reason)]


def _first_stop(row: Transcript, text: str) -> int:
    """Find the last letter of the first stop behind a new start."""
    places = [
        place
        for first, last in row.exons
        for place in range(first, last + 1)
        if place >= row.coding_first
    ]
    for at in range(0, len(places) - 2, 3):
        if "".join(text[place - 1] for place in places[at : at + 3]) in model.STOPS:
            return places[at + 2]
    raise AssertionError("no stop")
