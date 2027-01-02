# SPDX-License-Identifier: Apache-2.0
"""Small made-up genes with an edge in a rare place, on both strands."""

import pytest
from test_transcript import INTRON, PAD
from test_transcript_wide import cut

from varidex.rules import transcript as model
from varidex.rules.transcript import Loss, Transcript

START_OR_STOP = Loss(model.NOT_CLEAR, "site_of_the_exon_with_the_start_or_the_stop")
# Codon 5 is a stop after the change, and codon 6 can start the protein.
PLAIN = "CCCCC" + "ATG" + "GCA" * 4 + "ATG" + "GCA" * 5 + "TAAC"


class Gene:
    """A gene from its exons. A place counts the letters of the RNA from 0."""

    def __init__(self, *exons: str, start: int, stop: int) -> None:
        """Put the exons on a chromosome. `stop` is the last letter of the stop."""
        words = ", ".join(map(repr, exons))
        self._said = f"Gene({words}, start={start}, stop={stop})"
        self.text = PAD + INTRON.join(exons) + PAD
        self.exons, place = [], len(PAD) + 1
        for exon in exons:
            self.exons.append((place, place + len(exon) - 1))
            place += len(exon) + len(INTRON)
        self._letters = [
            at for first, last in self.exons for at in range(first, last + 1)
        ]
        self.row = Transcript(
            "T1", True, tuple(self.exons), self.at(start), self.at(stop)
        )

    def __repr__(self) -> str:
        """Give the call that makes this gene, for the text of a red test."""
        return self._said

    def at(self, place: int) -> int:
        """Give the place on the chromosome."""
        return self._letters[place]

    def cut(self, first: int, last: int, alt: str = "") -> list[list[Loss]]:
        """Replace letters of the chromosome. Give the answers of both strands."""
        return cut(first, last, alt, self.row, self.text)

    def one(self, first: int, last: int, alt: str = "") -> Loss:
        """Give the one answer that both strands have."""
        (plus,), (minus,) = self.cut(first, last, alt)
        assert plus == minus
        return plus

    def coding(self, place: int, size: int, alt: str = "") -> Loss:
        """Replace letters of the RNA."""
        return self.one(self.at(place), self.at(place) + size - 1, alt)


def plain(text: str = PLAIN, start: int = 5) -> Gene:
    """Give a gene with one exon. One letter stands after the stop."""
    return Gene(text, start=start, stop=len(text) - 2)


def test_red_test_shows_the_gene() -> None:
    """A person can make the same gene again from the text of a red test."""
    gene = Gene("CCATG", "GCATAAC", start=2, stop=10)
    assert repr(gene) == "Gene('CCATG', 'GCATAAC', start=2, stop=10)"


def test_letters_before_the_start_in_two_exons() -> None:
    """The start stands in exon 2, and the stop in the exon before the last one."""
    gene = Gene(
        "CCCCC", "CCATG" + "GCA" * 5, "GCA" * 5 + "TAACC", "CCC", start=7, stop=42
    )
    assert gene.coding(11, 1, "G").amino_acids == ((2, "A", "G"),)


def test_codon_of_the_start_and_the_stop_over_two_exons() -> None:
    """One letter of the start stands in exon 1, and one of the stop in exon 3."""
    gene = Gene("CCCA", "TG" + "GCA" * 6 + "TA", "ACCC", start=3, stop=26)
    assert gene.coding(7, 1, "G").amino_acids == ((2, "A", "G"),)


@pytest.mark.parametrize("number", [1, 3])
@pytest.mark.parametrize(
    "gene",
    [
        Gene("CCC", "CCA", "TG" + "GCA" * 6 + "TA", "ACC", "CCC", start=5, stop=28),
        Gene(
            "CCC",
            "ATG" + "GCA" * 4,
            "GCA" * 5,
            "GCA" * 4 + "TAA",
            "CCC",
            start=3,
            stop=47,
        ),
    ],
    ids=["one coding letter", "the start and the stop at an edge"],
)
def test_site_of_an_exon_with_an_edge_letter(gene: Gene, number: int) -> None:
    """The first or the last letter of the exon is an outer letter of the protein."""
    first, last = gene.exons[number]
    assert gene.one(first - 1, first - 1, "T") == START_OR_STOP
    assert gene.one(last + 1, last + 1, "C") == START_OR_STOP


def test_next_start_stands_in_the_frame() -> None:
    """An ATG in another frame does not start the same protein."""
    found = plain("CCATGGCACATGCAATGGCATAAC", 2).coding(2, 1, "G")
    assert (found.kind, found.next_start) == (model.START_LOST, 5)
    assert found.start_share == pytest.approx(12 / 18)


def test_no_start_after_the_usual_stop() -> None:
    """An ATG behind the stop starts another protein."""
    gene = Gene("CCATGGCAGCATAAATGGCATGACC", start=2, stop=13)
    assert gene.coding(2, 1, "G") == Loss(model.START_LOST)


def test_next_start_directly_behind_a_new_stop() -> None:
    """The place of the stop counts from the start, not from the front of the RNA."""
    found = plain().coding(17, 2, "TA")
    assert (found.kind, found.new_stop, found.next_start) == (model.STOP_GAINED, 5, 6)
    assert found.start_share == pytest.approx(5 / 11)


def test_new_stop_in_the_last_codon() -> None:
    """The protein misses one amino acid."""
    found = plain().coding(35, 2, "TA")
    assert (found.kind, found.new_stop) == (model.STOP_GAINED, 11)
    assert found.share == pytest.approx(1 / 11)


def test_rna_that_ends_with_the_last_amino_acid() -> None:
    """The stop goes, and each letter behind it."""
    assert plain().coding(38, 4) == Loss(model.STOP_LOST, stops=False)


def test_letter_that_is_not_known() -> None:
    """The reason has its name."""
    wanted = Loss(model.NOT_CLEAR, "letter_that_is_not_known")
    assert plain().coding(9, 1, "N") == wanted


def test_insertion_in_a_run() -> None:
    """Each place in the run gets the same letters, so it gives the same answer."""
    gene = plain("CCATGGCAAAAGCAGCATAAC", 2)
    wanted = [Loss(model.IN_FRAME, length_change=1)]
    first = gene.at(8)
    assert gene.cut(first, first - 1, "AAA") == [wanted] * 2


def test_numbers_are_complete_numbers() -> None:
    """A number of amino acids has no point, because a table and a sheet show it."""
    gene = Gene("CCATGGCA", "GCA" * 13, "GCA" * 5 + "TAAGCATGACC", start=2, stop=64)
    stop = gene.coding(50, 2, "TA")
    numbers = [
        stop.new_stop,
        plain().coding(5, 1, "G").next_start,
        gene.coding(62, 1, "C").length_change,
        gene.one(gene.at(11), gene.at(11) - 1, "GGG").length_change,
        gene.one(gene.exons[1][0] - 1, gene.exons[1][0] - 1, "T").length_change,
        gene.coding(6, 1, "G").amino_acids[0][0],
    ]
    assert numbers == [17, 6, 2, 1, -13, 2]
    assert {type(number) for number in numbers} == {int}


def test_absent_exon_makes_a_stop_at_the_joint() -> None:
    """Exon 2 has 39 letters. Without it, a T and AA stand side by side."""
    gene = Gene(
        "CCATG" + "GCA" * 3 + "T",
        "CA" + "GCA" * 12 + "G",
        "AA" + "GCA" * 5 + "TAACC",
        start=2,
        stop=73,
    )
    found = gene.one(gene.exons[1][0] - 1, gene.exons[1][0] - 1, "T")
    assert (found.kind, found.length_change) == (model.SPLICE, None)
    assert found.share == pytest.approx(1 - 12 / 69)


def test_absent_exon_leaves_no_stop() -> None:
    """The frame breaks and no stop comes. The answer keeps the letter of the site."""
    gene = Gene(
        "CCATG" + "GCA" * 3,
        "GCA" * 3 + "G",
        "CA" + "GCA" * 5 + "TAACC",
        start=2,
        stop=43,
    )
    second = gene.exons[1][1] + 2
    wanted = Loss(model.SPLICE, letter_change="T>C", stops=False)
    assert gene.one(second, second, "C") == wanted


def test_insertion_between_the_letters_of_a_site() -> None:
    """The change breaks the site on each side of the exon."""
    gene = Gene("CCATGGCA", "GCA" * 13, "GCA" * 5 + "TAACC", start=2, stop=64)
    first, last = gene.exons[1]
    for place in (first - 1, last + 2):
        found = gene.one(place, place - 1, "C")
        assert (found.kind, found.length_change) == (model.SPLICE, -13)


def test_complete_exon_with_one_site() -> None:
    """The change starts or ends at an outer letter of the exon."""
    gene = Gene("CCATGGCA", "GCA" * 13, "GCA" * 5 + "TAACC", start=2, stop=64)
    first, last = gene.exons[1]
    wanted = Loss(model.NOT_CLEAR, "a_whole_exon")
    assert gene.one(first, last + 1, "TTTTT") == wanted
    assert gene.one(first - 1, last, "TTTTT") == wanted


def test_no_answer_has_no_reason() -> None:
    """A change with no row stands outside the transcript."""
    assert model.one_kind([]) == (model.OUTSIDE, "")


def test_insertion_beside_a_site() -> None:
    """Behind the second letter of a site, both letters stay side by side."""
    gene = Gene("CCATGGCA", "GCA" * 13, "GCA" * 5 + "TAACC", start=2, stop=64)
    first, last = gene.exons[1]
    for place in (first - 2, last + 3):
        for (found,) in gene.cut(place, place - 1, "G"):
            assert found.kind == model.INTRON


def test_length_without_a_stop() -> None:
    """A coding part with no stop has no length. The model does not invent one."""
    assert model._coding_letters(model._Rna(("CATG", "GCATAA"), 1)) == 6
    with pytest.raises(ValueError, match="has a stop"):
        model._coding_letters(model._Rna(("CATG", "GCA"), 1))
