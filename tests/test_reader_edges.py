# SPDX-License-Identifier: Apache-2.0
"""The edges of the reader: one place more, one read less, one form beside another."""

import duckdb
import pytest
from made_genome import Genome, counts, table

from varidex.read_source import ReadError


@pytest.mark.parametrize("more", [",<NON_REF>", ",.", ",<*>"])
def test_the_other_copy_has_no_name(genome: Genome, more: str) -> None:
    """Three marks in ALT say that the file does not know the other form."""
    alt = genome.other("chr21", 500) + more
    found = table(genome.read(genome.row("chr21", 500, alt, "1/2")), "changes")
    (row,) = found
    assert (row["zygosity"], row["zygosity_reason"]) == (None, "other_copy_not_named")


@pytest.mark.parametrize("alt", ["<NON_REF>", "<*>", "."])
def test_a_row_with_no_change(genome: Genome, alt: str) -> None:
    """The same marks alone say that the machine read the reference."""
    rows = table(
        genome.read(genome.row("chr21", 500, alt, "0/0", cells="30:99:30")), "coverage"
    )
    assert [row["state"] for row in rows if row["start"] == 500] == ["read_pass"]


def test_a_change_with_an_end(genome: Genome) -> None:
    """A row with a change covers its own letters only, and not a block after it."""
    run = genome.read(genome.row("chr21", 500, info="END=520"))
    parts = [
        (row["start"], row["end"], row["state"])
        for row in table(run, "coverage")
        if row["chrom"] == "chr21"
    ]
    assert parts == [(1, 499, "not_read"), (501, genome.contigs["chr21"], "not_read")]


def test_a_chromosome_with_no_row(genome: Genome) -> None:
    """All of it is not read, from the first place to the last one."""
    run = genome.read(genome.row("chr21", 500))
    parts = [
        (row["start"], row["end"], row["state"])
        for row in table(run, "coverage")
        if row["chrom"] == "chr22"
    ]
    assert parts == [(1, genome.contigs["chr22"], "not_read")]


def test_counts_of_each_form(genome: Genome) -> None:
    """The step counts each kind of form and each state, and it also says zero."""
    other = genome.other("chr21", 500)
    run = genome.read(
        genome.row("chr21", 500, f"{other},<DEL>,*,<*>", "0/1"),
        genome.row("chr21", 600, gt="0/0"),
        genome.row("chr21", 700, gt="./."),
        genome.row("chr22", 500, ".", "0/0"),
    )
    found = counts(run)["by_chromosome"]
    names = ("forms", "forms_carried", "forms_not_carried", "forms_not_read")
    kinds = ("any_other", "other_form", "spanning_deletion")
    left_out = [f"forms_left_out_{kind}" for kind in kinds]
    assert [found["chr21"][name] for name in names] == [3, 1, 1, 1]
    assert [found["chr21"][name] for name in left_out] == [1, 1, 1]
    assert [found["chrX"][name] for name in (*names, *left_out)] == [0] * 7


def test_one_read(genome: Genome) -> None:
    """One read is enough for a share."""
    run = genome.read(genome.row("chr21", 500, cells="1:9:0,1"))
    (row,) = table(run, "changes")
    assert row["alt_share"] == 1


@pytest.mark.parametrize("size", [1, 2])
def test_forms_with_no_shared_letter(genome: Genome, size: int) -> None:
    """A change of the size that also changes the first letter is no clean one."""
    letters = genome.letters["chr21"]
    place = next(
        n for n in range(500, 900) if len(set(letters[n - 1 : n + 1]) | {"C"}) == 3
    )
    alt = "C" * (3 - size)
    row = genome.row("chr21", place, alt, ref=letters[place - 1 : place - 1 + size])
    (found,) = table(genome.read(row), "changes")
    assert (len(found["ref"]), len(found["alt"])) == (size, 3 - size)
    assert found["kind"] == "other"


def _open(genome: Genome, *places: int) -> None:
    """Leave letters of the reference open. The public letter of each one is R."""
    folder = genome.own_databases() / "reference-grch38-made-up"
    path = folder / "reference.fa"
    head, _, rest = path.read_text().partition(">chr21")
    first, _, body = rest.partition("\n")
    new, count = [], 0
    for letter in body:
        count += letter != "\n"
        new.append("N" if letter != "\n" and count in places else letter)
    path.write_text(f"{head}>chr21{first}\n{''.join(new)}")
    with (folder / "open_letters.tsv").open("a") as file:
        file.writelines(f"chr21\t{place}\tR\n" for place in places)


def test_open_letters_of_the_reference(genome: Genome) -> None:
    """A file can name the letter that the reference leaves open, also at the end."""
    _open(genome, 501, 700, 800)
    before, other = genome.letter("chr21", 500), genome.other("chr21", 850)
    run = genome.read(
        genome.row("chr21", 500, before, ref=f"{before}A"),
        genome.row("chr21", 700, "C", ref="G"),
        genome.row("chr21", 800, "C,T", "1/2", ref="A", cells="30:99:0,15,15"),
        genome.row("chr21", 850, other),
    )
    rows = table(run, "changes")
    assert [(row["src_pos"], row["ref"], row["alt"]) for row in rows] == [
        (500, f"{before}N", before),
        (700, "N", "C"),
        (800, "N", "C"),
        (800, "N", "T"),
        (850, genome.letter("chr21", 850), other),
    ]


def test_hard_regions(genome: Genome) -> None:
    """A region counts when it holds one letter of the change. Each kind counts once."""
    path = (
        next(genome.own_databases().glob("giab-stratifications-*")) / "regions.parquet"
    )
    with duckdb.connect() as connection:
        old = connection.read_parquet(str(path))
        columns = old.columns
        old.filter("false").to_table("own")
        for chrom, kind, first, last in (
            ("chr21", "one", 400, 499),
            ("chr21", "one", 503, 510),
            ("chr21", "two", 480, 500),
            ("chr21", "two", 520, 530),
            ("chr21", "three", 502, 502),
            ("chr21", "four", 504, 600),
        ):
            values = {"chrom": chrom, "kind": kind, "first": first, "last": last}
            connection.execute(
                "INSERT INTO own VALUES (?, ?, ?, ?)", [values[x] for x in columns]
            )
        connection.table("own").write_parquet(str(path))
    letters = genome.letters["chr21"]
    alt = "".join("C" if letter != "C" else "A" for letter in letters[499:502])
    run = genome.read(genome.row("chr21", 500, alt, ref=letters[499:502]))
    (row,) = table(run, "quality")
    assert row["hard_regions"] == ["three", "two"]


def test_two_rows_of_one_place(genome: Genome) -> None:
    """Two rows can start at the same place, and the file stays in order."""
    letters = genome.letters["chr21"]
    here = [x for x in "ACGT" if x != letters[499]]
    run = genome.read(*(genome.row("chr21", 500, letter, "./1") for letter in here[:2]))
    assert [row["src_pos"] for row in table(run, "changes")] == [500, 500]


def test_a_genotype_with_no_form(genome: Genome) -> None:
    """A row with no named form cannot have a genotype that names one."""
    with pytest.raises(ReadError, match=r"names a form that the row does not have$"):
        genome.read(genome.row("chr21", 500, ".", "0/1"))


def test_one_row_after_the_end(genome: Genome) -> None:
    """One row of many that ends after the contig stops the step."""
    last = genome.contigs["chr21"]
    rows = (
        genome.row("chr21", 500),
        genome.row("chr21", last, ".", "0/0", info=f"END={last + 1}"),
    )
    with pytest.raises(ReadError, match=r"ends after the end of the contig$"):
        genome.read(*rows)
