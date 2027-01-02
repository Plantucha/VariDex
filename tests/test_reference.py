# SPDX-License-Identifier: Apache-2.0
"""Each letter that the file or the public reference leaves open gets a right answer."""

from pathlib import Path
from string import ascii_uppercase

import pytest
from made_genome import Genome, table

import build_db
from varidex.reference import Contig, fit_forms, read_contigs

# Line length 6. R (A or G) stands at 9, in the second line, and B at 13 in the third.
LETTERS = "ACGTACGTRTACBCcagT"


@pytest.fixture
def reference(tmp_path: Path) -> Path:
    """Return a small reference in the form of the program."""
    source, folder = tmp_path / "public.fa", tmp_path / "db"
    lines = [LETTERS[n : n + 6] for n in range(0, len(LETTERS), 6)]
    source.write_text(">one\nAC\n>two\n" + "\n".join(lines) + "\n", encoding="ascii")
    index = tmp_path / "public.fa.fai"
    index.write_text("one\t2\t5\t2\t3\ntwo\t18\t13\t6\t7\n", encoding="ascii")
    folder.mkdir()
    assert build_db.build_reference(source, index, folder) == 2
    return folder / "reference.fa"


def test_open_letters_become_n(reference: Path) -> None:
    """The reference keeps its length and its other letters, and the list has both."""
    text = reference.read_text("ascii")
    letters = text.partition(">two\n")[2].replace("\n", "")
    assert letters == LETTERS.replace("R", "N").replace("B", "N")
    listed = (reference.parent / "open_letters.tsv").read_text("ascii")
    assert listed == "two\t9\tR\ntwo\t13\tB\n"
    assert read_contigs(reference)["one"].open_letters == {}


@pytest.mark.parametrize(
    ("pos", "ref", "alt", "wanted"),
    [
        (9, "N", "T", None),
        (9, "A", "T", ("N", "T")),
        (9, "G", "A", ("N", "A")),
        (9, "R", "T", ("N", "T")),
        (9, "C", "T", None),
        (9, "GT", "G", ("NT", "N")),
        (8, "TGT", "TG", ("TNT", "TN")),
        (8, "TGT", "T", ("TNT", "T")),
        (13, "T", "A", ("N", "A")),
        (13, "A", "T", None),
        (5, "N", "G", ("A", "G")),
        (4, "TNN", "T", ("TAC", "T")),
        (6, "NNT", "N", ("CGT", "C")),
        (15, "N", "T", ("C", "T")),
        (18, "NA", "N", ("TA", "T")),
        (5, "G", "N", None),
    ],
)
def test_fit(
    reference: Path, pos: int, ref: str, alt: str, wanted: tuple[str, str] | None
) -> None:
    """A letter that can be the same becomes the one of the reference, no other."""
    contig = read_contigs(reference)["two"]
    found = list(fit_forms(reference, contig, [(7, 2, pos, ref, alt)]))
    assert found == ([] if wanted is None else [(7, 2, *wanted)])


@pytest.mark.parametrize(
    ("public", "agreed"),
    [
        ("R", "AGNR"),
        ("Y", "CNTY"),
        ("S", "CGNS"),
        ("W", "ANTW"),
        ("K", "GKNT"),
        ("M", "ACMN"),
        ("B", "BCGNT"),
        ("D", "ADGNT"),
        ("H", "ACHNT"),
        ("V", "ACGNV"),
        ("N", "N"),
    ],
)
def test_each_open_letter(tmp_path: Path, public: str, agreed: str) -> None:
    """A public letter agrees with itself, with N, and with the ones it names."""
    path = tmp_path / "one.fa"
    path.write_text("Z\n", encoding="ascii")
    contig = Contig(1, 0, 1, 2, {1: public})
    forms = [(row, 1, 1, letter, "-") for row, letter in enumerate(ascii_uppercase)]
    found = [ascii_uppercase[row] for row, *_ in fit_forms(path, contig, forms)]
    assert [letter for letter in found if letter != "Z"] == sorted(agreed)


def test_reader_keeps_the_form_of_the_file(genome: Genome) -> None:
    """A row with N in REF counts, and the source columns still show the N."""
    letter, other = genome.letter("chr21", 500), genome.other("chr21", 500)
    row = genome.row("chr21", 500, ref="N")
    (found,) = table(genome.read(row), "changes")
    assert (found["ref"], found["alt"]) == (letter, other)
    assert (found["src_ref"], found["src_alt"]) == ("N", other)


def test_deletion_with_n_in_ref_and_alt(genome: Genome) -> None:
    """ALT changes together with REF, and the source column keeps the N."""
    letters = genome.letters["chr21"][499:501]
    (found,) = table(genome.read(genome.row("chr21", 500, "N", ref="NN")), "changes")
    assert found["src_alt"] == "N"
    assert found["kind"] == "del"
    assert found["ref"][-1:] in letters
