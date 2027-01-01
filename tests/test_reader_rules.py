# SPDX-License-Identifier: Apache-2.0
"""Rules of the reader for neighbours, small letters, depths and shares."""

import pytest
from made_genome import Genome, table

from varidex import read_tables


def test_neighbours_of_long_forms(genome: Genome) -> None:
    """The distance starts at the last base of a long form, on both of its sides."""
    letters = genome.letters["chr21"]

    def four(pos: int) -> str:
        ref = letters[pos - 1 : pos + 3]
        alt = "".join("C" if letter != "C" else "A" for letter in ref)
        return genome.row("chr21", pos, alt, ref=ref)

    def deletion(pos: int, size: int) -> str:
        ref = letters[pos - 1 : pos + size]
        return genome.row("chr21", pos, ref[0], ref=ref)

    run = genome.read(
        *(four(500), genome.row("chr21", 504)),
        *(four(520), genome.row("chr21", 525)),
        *(four(540), genome.row("chr21", 546)),
        *(deletion(600, 6), genome.row("chr21", 601, gt="0/0")),
        genome.row("chr21", 607),
        *(deletion(700, 20), genome.row("chr21", 703), genome.row("chr21", 715)),
        *(deletion(800, 6), genome.row("chr21", 803, gt="0/0")),
        # 1,024 starts a cell of the search, and the long deletion covers three cells.
        *(genome.row("chr21", 1_022), genome.row("chr21", 1_024)),
        *(deletion(2_000, 150), genome.row("chr21", 2_151)),
    )
    rows = table(run, "changes")
    # A deletion can move to the left, so its own place stays out of this test.
    for row in rows:
        if row["kind"] == "del":
            assert row["pos"] == row["src_pos"]
    near = {row["src_pos"] for row in rows if row["near_change"]}
    right = {500, 504, 520, 525, 600, 607, 700, 703, 715}
    assert near == right | {1_022, 1_024, 2_000, 2_151}


@pytest.mark.parametrize("small_reference", [False, True])
def test_small_letters(genome: Genome, small_reference: bool) -> None:
    """The table has capitals, and the source columns keep the form of the file."""
    if small_reference:
        genome.small_letters()
    letter = genome.letter("chr21", 500).upper()
    other = genome.other("chr21", 500)
    insert = letter + other.lower() * 2
    small = genome.letter("chr21", 700).lower()
    run = genome.read(
        genome.row("chr21", 500, insert, ref=letter),
        genome.row("chr21", 700, genome.other("chr21", 700).lower(), ref=small),
    )
    first, second = table(run, "changes")
    assert (first["kind"], first["src_alt"]) == ("ins", insert)
    assert (second["kind"], second["src_ref"]) == ("snv", small)
    for row in (first, second):
        assert (row["ref"] + row["alt"]).isupper()


def test_shared_regions_are_the_public_ones() -> None:
    """The regions are those of the Genome Reference Consortium for GRCh38."""
    assert read_tables.SHARED_REGIONS == {
        "chrX": ((10_001, 2_781_479), (155_701_383, 156_030_895)),
        "chrY": ((10_001, 2_781_479), (56_887_903, 57_217_415)),
    }


def test_lowest_depth_of_a_block(genome: Genome) -> None:
    """A block with both depths shows the lowest one."""
    block = genome.row("chr21", 1, ".", "0/0", info="END=99;MIN_DP=3", cells="50:9:50")
    assert table(genome.read(block), "coverage")[0]["min_depth"] == 3


def test_share_with_an_absent_count(genome: Genome) -> None:
    """One absent count of a row leaves the share of each of its forms open."""
    here = genome.letter("chr21", 500)
    first, second = [letter for letter in "ACGT" if letter != here][:2]
    row = genome.row("chr21", 500, f"{first},{second}", "1/2", cells="30:99:.,15,15")
    found = table(genome.read(row), "changes")
    assert [change["alt_share"] for change in found] == [None, None]


@pytest.mark.parametrize(("ref", "anchor"), [("N", "n"), ("n", "N")])
def test_open_letter_in_two_sizes(genome: Genome, ref: str, anchor: str) -> None:
    """A small and a capital N are the same open letter, in REF and in ALT."""
    run = genome.read(genome.row("chr21", 500, f"{anchor}CC", ref=ref))
    (row,) = table(run, "changes")
    assert row["kind"] == "ins"
    assert row["alt"] == row["ref"] + row["alt"][1:]
    assert "N" not in row["ref"] + row["alt"]


def test_move_over_small_letters(genome: Genome) -> None:
    """A change that moves to the left takes no small letter from the reference."""
    letters = genome.letters["chr21"]
    end = next(
        place
        for place in range(600, len(letters))
        if len(set(letters[place - 2 : place + 1])) == 1
    )
    genome.small_letters()
    run = genome.read(genome.row("chr21", end, letters[end - 1], ref=letters[end] * 2))
    (row,) = table(run, "changes")
    assert row["pos"] < row["src_pos"]
    assert (row["ref"] + row["alt"]).isupper()
