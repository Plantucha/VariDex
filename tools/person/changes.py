# SPDX-License-Identifier: Apache-2.0
"""The changes that the made-up person has on purpose, each with its right answer.

The answers come from the way the changes are made. No tool that the program uses
writes an answer here, so an error of a tool stays visible.
"""

from __future__ import annotations

from dataclasses import dataclass

from person.genome import (
    COMPLEMENT,
    GENES,
    INSERT_CODON,
    INTRON_MARK,
    MISSENSE_CODON,
    NO_GENE_CONTIG,
    PAIR_CODON,
    SILENT_CODON,
    STOP_CODON,
    Gene,
    near_genes,
)

REPEAT_START = 9_601  # the letter before the first CA of the repeat
REPEAT_COUNT = 8
TWO_INDELS = 9_801
GAP = (9_001, 9_300)
LOW_READS = (11_001, 11_003)

# Letters that must stand in the reference, so that a right answer is known.
FIXED_LETTERS = {
    "chr21": {
        REPEAT_START: "G" + "CA" * REPEAT_COUNT + "T",
        TWO_INDELS: "GCATG",
        1_001: "C",
        1_101: "A",
        1_201: "G",
        1_301: "T",
        1_401: "C",
        1_501: "C",
        1_601: "G",
        1_701: "A",
    },
    "chr22": {2_001: "G"},
    "chrX": {5_001: "T"},
}


@dataclass(frozen=True)
class Form:
    """One changed form of a row: its left-aligned place and its effects by gene."""

    pos: int
    ref: str
    alt: str
    effects: dict[str, str]


@dataclass(frozen=True)
class Row:
    """One row of the genome file that names at least one changed form."""

    cases: tuple[str, ...]
    chrom: str
    pos: int
    ref: str
    forms: tuple[Form, ...]
    alts: tuple[str, ...]
    genotype: str
    depth: int
    quality: int | None
    counts: tuple[int, ...]
    passed: bool = True
    symbolic: tuple[str, ...] = ()


def _single(
    cases: tuple[str, ...],
    chrom: str,
    pos: int,
    letters: str,
    effects: dict[str, str] | None = None,
    genotype: str = "0/1",
    depth: int = 30,
    quality: int | None = 99,
    counts: tuple[int, int] = (15, 15),
    *,
    passed: bool = True,
) -> Row:
    """Return a row with one changed letter. `letters` is as `C>T`."""
    ref, alt = letters.split(">")
    known = near_genes(chrom, pos) if effects is None else effects
    return Row(
        cases=cases,
        chrom=chrom,
        pos=pos,
        ref=ref,
        forms=(Form(pos, ref, alt, known),),
        alts=(alt,),
        genotype=genotype,
        depth=depth,
        quality=quality,
        counts=counts,
        passed=passed,
    )


def _in_gene(
    cases: tuple[str, ...],
    gene: Gene,
    place: int,
    letters: str,
    effect: str,
    genotype: str = "0/1",
    depth: int = 30,
    *,
    passed: bool = True,
) -> Row:
    """Return a row with one changed letter, given in the direction of the gene."""
    if gene.strand == "-":
        letters = letters.translate(COMPLEMENT)
    half = depth // 2
    return _single(
        cases,
        gene.chrom,
        place,
        letters,
        effects={gene.symbol: effect, **near_genes(gene.chrom, place)},
        genotype=genotype,
        depth=depth,
        counts=(half, depth - half) if genotype == "0/1" else (0, depth),
        passed=passed,
    )


def _rows_in_genes() -> list[Row]:
    first, second, third = GENES
    missense, stop = "missense_variant", "stop_gained"
    insert = first.coding_place(INSERT_CODON, 1)
    intron = first.intron_place(INTRON_MARK + 1)
    others = near_genes("chr21", insert)
    het, hom = ("single_letter", "het"), ("single_letter", "hom")
    other_strand = ("single_letter", "het", "other_strand")
    beside = ("next_to_each_other",)
    change_place = first.coding_place(MISSENSE_CODON, 0)
    silent_place = first.coding_place(SILENT_CODON, 2)
    stop_place = first.coding_place(STOP_CODON, 0)
    return [
        _in_gene(het, first, change_place, "G>A", missense),
        _in_gene(hom, first, silent_place, "T>C", "synonymous_variant", "1/1"),
        _in_gene(("fail_row",), first, stop_place, "C>T", stop, passed=False),
        Row(
            cases=("deletion",),
            chrom="chr21",
            pos=intron,
            ref="GCT",
            forms=(Form(intron, "GCT", "G", {**others, "MADEUP1": "intron_variant"}),),
            alts=("G",),
            genotype="0/1",
            depth=28,
            quality=99,
            counts=(14, 14),
        ),
        Row(
            cases=("insertion",),
            chrom="chr21",
            pos=insert,
            ref="G",
            forms=(
                Form(insert, "G", "GTT", {**others, "MADEUP1": "frameshift_variant"}),
            ),
            alts=("GTT",),
            genotype="0/1",
            depth=32,
            quality=99,
            counts=(17, 15),
        ),
        _in_gene(beside, first, first.coding_place(PAIR_CODON, 0), "G>A", missense),
        _in_gene(beside, first, first.coding_place(PAIR_CODON, 1), "C>T", missense),
        _in_gene(other_strand, second, second.coding_place(STOP_CODON, 0), "C>T", stop),
        _in_gene(
            other_strand, second, second.intron_place(0), "G>A", "splice_donor_variant"
        ),
        _in_gene(
            ("haploid_x", "single_letter"),
            third,
            third.coding_place(MISSENSE_CODON, 0),
            "G>A",
            missense,
            genotype="1",
            depth=16,
        ),
    ]


def _two_letters(case: str, pos: int, genotype: str, counts: tuple[int, ...]) -> Row:
    """Return a row that names two changed letters for one place, C>A and C>T."""
    known = near_genes("chr21", pos)
    return Row(
        cases=("two_forms_in_one_row", case),
        chrom="chr21",
        pos=pos,
        ref="C",
        forms=(Form(pos, "C", "A", known), Form(pos, "C", "T", known)),
        alts=("A", "T"),
        genotype=genotype,
        depth=30,
        quality=99,
        counts=counts,
    )


def _rows_with_poor_data() -> list[Row]:
    return [
        _single(("low_depth",), "chr21", 1_001, "C>T", depth=6, counts=(3, 3)),
        _single(("low_quality",), "chr21", 1_101, "A>G", quality=12),
        _single(
            ("not_called",),
            "chr21",
            1_201,
            "G>A",
            genotype="./.",
            depth=2,
            quality=None,
            counts=(1, 1),
        ),
    ]


def _rows_between_genes() -> list[Row]:
    repeat_row = REPEAT_START + 2 * (REPEAT_COUNT - 1)
    near_repeat = near_genes("chr21", REPEAT_START)
    near_indels = near_genes("chr21", TWO_INDELS)
    return [
        _single(
            ("not_carried",), "chr21", 1_301, "T>C", genotype="0/0", counts=(29, 1)
        ),
        _two_letters("both_carried", 1_401, "1/2", (0, 16, 14)),
        _two_letters("one_carried", 1_501, "0/2", (15, 1, 14)),
        _single(("phased",), "chr21", 1_601, "G>T", genotype="1|0"),
        Row(
            cases=("symbolic_form",),
            chrom="chr21",
            pos=1_701,
            ref="A",
            forms=(Form(1_701, "A", "G", near_genes("chr21", 1_701)),),
            alts=("G",),
            genotype="0/1",
            depth=30,
            quality=99,
            counts=(15, 15, 0),
            symbolic=("<*>",),
        ),
        Row(
            cases=("deletion_in_repeat", "not_left_aligned"),
            chrom="chr21",
            pos=repeat_row,
            ref="ACA",
            forms=(Form(REPEAT_START, "GCA", "G", near_repeat),),
            alts=("A",),
            genotype="0/1",
            depth=26,
            quality=90,
            counts=(14, 12),
        ),
        Row(
            cases=("two_forms_in_one_row", "deletion_and_insertion"),
            chrom="chr21",
            pos=TWO_INDELS,
            ref="GCA",
            forms=(
                Form(TWO_INDELS, "GCA", "G", near_indels),
                Form(TWO_INDELS, "G", "GTT", near_indels),
            ),
            alts=("G", "GTTCA"),
            genotype="1/2",
            depth=30,
            quality=99,
            counts=(0, 15, 15),
        ),
        _single(("contig_without_annotation",), NO_GENE_CONTIG, 2_001, "G>C"),
        _single(
            ("haploid_x", "haploid_not_carried"),
            "chrX",
            5_001,
            "T>C",
            genotype="0",
            depth=15,
            counts=(14, 1),
        ),
    ]


def planned_rows() -> list[Row]:
    """Return each row with a changed form, in the order of the file."""
    rows = _rows_in_genes() + _rows_with_poor_data() + _rows_between_genes()
    return sorted(rows, key=lambda row: (row.chrom, row.pos))
