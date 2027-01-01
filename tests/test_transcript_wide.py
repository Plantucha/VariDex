# SPDX-License-Identifier: Apache-2.0
"""A change that is too wide for the model: over an end, or over two exons."""

import pytest
from test_transcript import ESCAPE, GENE, SWAP, made_up, reader

from varidex.rules import transcript as model
from varidex.rules.transcript import Loss, Transcript

OVER = Loss(model.NOT_CLEAR, "over_the_end_of_the_transcript")
MORE = Loss(model.NOT_CLEAR, "more_than_one_exon")
JOINED = Loss(model.NOT_CLEAR, "both_sites_of_one_intron")
ONE, TWO, THREE, FOUR = made_up()[0].exons
FRONT, BACK = ONE[0], FOUR[1]
START, STOP = made_up()[0].coding_first, made_up()[0].coding_last


def cut(
    first: int, last: int, alt: str = "", row: Transcript | None = None, text: str = ""
) -> list[list[Loss]]:
    """Replace the letters from one place to another: the plus strand, then the other.

    A cut in a run of equal letters has more places. Each strand gives its own ones.
    """
    row, text = row or made_up()[0], text or GENE
    far = len(text) + 1
    turned = text[::-1].translate(SWAP)
    exons = tuple((far - b, far - a) for a, b in reversed(row.exons))
    other = Transcript(
        "T2", False, exons, far - row.coding_last, far - row.coding_first
    )
    plus = text[first - 1 : last]
    minus = plus[::-1].translate(SWAP)
    back = alt[::-1].translate(SWAP)
    return [
        model.losses(row, first, plus, alt, reader(text), ESCAPE),
        model.losses(other, far - last, minus, back, reader(turned), ESCAPE),
    ]


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (FRONT - 3, START + 1),
        (FRONT - 1, FRONT),
        (FRONT - 3, START - 2),
        (FRONT - 3, ONE[1]),
        (FRONT - 3, TWO[0] + 5),
        (FRONT - 3, BACK + 3),
        (STOP, BACK + 3),
        (BACK, BACK + 1),
        (STOP + 2, BACK + 3),
        (FOUR[0], BACK + 1),
        (THREE[0] + 20, BACK + 3),
    ],
    ids=[
        "the start",
        "one letter of the front",
        "only letters before the start",
        "the complete first exon",
        "an inner exon to the front",
        "the complete gene",
        "the stop",
        "one letter of the back",
        "only letters after the stop",
        "the complete last exon",
        "an inner exon to the back",
    ],
)
@pytest.mark.parametrize("alt", ["", "TTTTT"], ids=["deletion", "replacement"])
def test_over_an_end(first: int, last: int, alt: str) -> None:
    """Nobody knows where the RNA then starts or ends. Both strands say so."""
    for answers in cut(first, last, alt):
        assert OVER in answers


@pytest.mark.parametrize(
    ("first", "last"), [(FRONT - 4, FRONT - 1), (BACK + 1, BACK + 4)]
)
def test_beside_an_end(first: int, last: int) -> None:
    """A change that touches no letter of the transcript stays outside."""
    assert cut(first, last, "GTGTG") == [[Loss(model.OUTSIDE)]] * 2


@pytest.mark.parametrize(
    ("first", "last"), [(FRONT, FRONT + 2), (BACK - 2, BACK), (BACK, BACK)]
)
def test_the_outer_letter_itself(first: int, last: int) -> None:
    """A change that ends at the outer letter does not go over the end."""
    assert cut(first, last, "GTGTG") == [[Loss(model.UTR)]] * 2


@pytest.mark.parametrize("plus", [True, False])
@pytest.mark.parametrize(
    ("first", "last"), [(8, 42), (8, 12), (38, 42), (10, 40), (11, 41)]
)
def test_gene_with_one_exon(plus: bool, first: int, last: int) -> None:
    """The one exon is the first and the last. All of it can go."""
    text = "C" * 10 + "ATG" + "GCA" * 8 + "TAA" + "C" * 10
    row = Transcript("T3", True, ((11, 40),), 11, 40)
    assert OVER in cut(first, last, "", row, text)[0 if plus else 1]


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (TWO[0] + 20, THREE[0] + 5),
        (TWO[1], THREE[0]),
        (ONE[1], TWO[0] + 5),
        (THREE[0] + 20, FOUR[0] + 5),
        (TWO[0] - 1, THREE[1] + 1),
        (ONE[1] - 3, FOUR[0] + 5),
    ],
    ids=[
        "the middle of two exons",
        "one letter of each exon",
        "the last letter of the first exon",
        "into the last exon",
        "two complete exons",
        "four exons",
    ],
)
@pytest.mark.parametrize("alt", ["", "TTTTT"], ids=["deletion", "replacement"])
def test_more_than_one_exon(first: int, last: int, alt: str) -> None:
    """The loss of the first exon alone is a wrong answer for all of them."""
    for answers in cut(first, last, alt):
        assert MORE in answers


def test_over_an_end_comes_first() -> None:
    """A change can go over an end and touch two exons. It has one reason."""
    assert cut(FRONT - 3, TWO[0] + 5, "GTGTG") == [[OVER]] * 2


def test_one_exon_keeps_its_answer() -> None:
    """One exon, or a part of it with its site, is no wide change."""
    for first, last in ((TWO[0] + 20, TWO[1] + 3), (TWO[0] - 3, TWO[1] - 20)):
        for (found,) in cut(first, last, "TTTTT"):
            assert (found.kind, found.length_change) == (model.SPLICE, -20)
    whole = [Loss(model.NOT_CLEAR, "a_whole_exon")]
    assert cut(TWO[0] - 3, TWO[1] + 3, "TTTTT") == [whole] * 2


def test_end_of_the_first_exon() -> None:
    """A deletion that ends at the last letter of the first exon.

    From inside the transcript it is a change of the exon. From before it, the end goes.
    """
    for answers in cut(START + 6, ONE[1], "GTGTG"):
        assert not {OVER, MORE} & set(answers)
    assert cut(FRONT - 3, ONE[1], "GTGTG") == [[OVER]] * 2


@pytest.mark.parametrize("alt", ["", "CCCCC"], ids=["deletion", "replacement"])
@pytest.mark.parametrize("gap", [(ONE, TWO), (TWO, THREE), (THREE, FOUR)])
@pytest.mark.parametrize(
    ("front", "back"),
    [(1, -1), (2, -1), (1, -2), (2, -2), (1, 0), (0, -1), (-4, -1), (1, 5)],
    ids=[
        "the complete intron",
        "its first letter stays",
        "its last letter stays",
        "the first and the last letter stay",
        "one letter of the next exon",
        "one letter of the exon before",
        "a part of the exon before",
        "a part of the next exon",
    ],
)
def test_loss_of_an_intron(
    gap: tuple[tuple[int, int], tuple[int, int]], front: int, back: int, alt: str
) -> None:
    """Both sites go together, so the cell does not have to leave an exon out."""
    (_, last), (first, _) = gap
    for answers in cut(last + front, first + back, alt):
        assert JOINED in answers


@pytest.mark.parametrize(("front", "back"), [(3, -1), (1, -3), (3, -3)])
def test_one_site_stays(front: int, back: int) -> None:
    """A change that leaves one site complete is no loss of the intron."""
    (_, last), (first, _) = TWO, THREE
    for answers in cut(last + front, first + back, "GTGTG"):
        assert JOINED not in answers


def test_order_of_the_reasons() -> None:
    """An exon with its intron has the new reason. Two exons have the old one."""
    for answers in cut(TWO[0], THREE[0] - 1, "GTGTG"):
        assert answers == [JOINED]
    for answers in cut(TWO[1], THREE[0], "CCCCC"):
        assert answers == [MORE]


def test_insertion_in_an_intron_of_two_letters() -> None:
    """An insertion takes no letter, so it cannot take both sites."""
    text = "C" * 10 + "ATGGCA" + "GT" + "GCA" * 5 + "TAA" + "C" * 10
    row = Transcript("T4", True, ((11, 16), (19, 36)), 11, 36)
    for answers in cut(18, 17, "C", row, text):
        assert JOINED not in answers
    assert cut(17, 18, "", row, text) == [[JOINED]] * 2


@pytest.mark.parametrize("alt", ["", "C"], ids=["deletion", "replacement"])
def test_one_letter_in_an_intron_of_three_letters(alt: str) -> None:
    """The middle letter belongs to both sites."""
    text = "C" * 10 + "ATGGCA" + "GTA" + "GCA" * 5 + "TAA" + "C" * 10
    row = Transcript("T5", True, ((11, 16), (20, 37)), 11, 37)
    assert cut(18, 18, alt, row, text) == [[JOINED]] * 2


def test_exon_letter_beside_an_intron_of_one_letter() -> None:
    """The letter stands in no site. The one letter of the intron is in both."""
    text = "C" * 10 + "ATGGCA" + "G" + "GCA" * 5 + "TAA" + "C" * 10
    row = Transcript("T6", True, ((11, 16), (18, 35)), 11, 35)
    for place in (16, 18):
        for answers in cut(place, place, "T", row, text):
            assert JOINED not in answers
    assert cut(17, 17, "T", row, text) == [[JOINED]] * 2
