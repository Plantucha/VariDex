# SPDX-License-Identifier: Apache-2.0
"""Made-up reference and genes: three short contigs named like real ones."""

from __future__ import annotations

import random
from dataclasses import dataclass

LENGTHS = {"chr21": 12_000, "chr22": 4_000, "chrX": 8_000}
NO_GENE_CONTIG = "chr22"
LINE = 60
STOPS = ("TAA", "TAG", "TGA")
CODONS = [a + b + c for a in "ACGT" for b in "ACGT" for c in "ACGT"]
SENSE = [codon for codon in CODONS if codon not in STOPS]
COMPLEMENT = str.maketrans("ACGT", "TGCA")

# Each gene has the same plan. CDS of 100 codons in three exons, 30 and 40 letters that
# are not translated. Codons at fixed places make the right answer of a change known.
CODON_COUNT = 100
UTR_5, UTR_3 = 30, 40
EXON_CDS = (90, 150, 60)
INTRONS = (200, 180)
MISSENSE_CODON = 5
SILENT_CODON = 10
STOP_CODON = 15
INSERT_CODON = 35
PAIR_CODON = 50
FIXED_CODONS = {
    0: "ATG",
    MISSENSE_CODON: "GAA",
    SILENT_CODON: "CTT",
    STOP_CODON: "CAA",
    INSERT_CODON: "AGC",
    INSERT_CODON + 1: "ATG",
    PAIR_CODON: "GCT",
    CODON_COUNT - 1: "TAA",
}
INTRON_MARK = 100  # offset in the first intron of the letters AGCTAA
INTRON_LETTERS = "AGCTAA"
NEAR_GENE = 5_000


def reverse_complement(letters: str) -> str:
    """Return the other strand."""
    return letters.translate(COMPLEMENT)[::-1]


@dataclass(frozen=True)
class Gene:
    """One made-up gene with one transcript."""

    number: int
    chrom: str
    start: int
    strand: str

    @property
    def symbol(self) -> str:
        """Return the made-up gene name."""
        return f"MADEUP{self.number}"

    def id(self, letter: str) -> str:
        """Return an identifier in the Ensembl form, far above the real numbers."""
        return f"ENS{letter}{90_000_000_000 + self.number:011d}"

    @property
    def length(self) -> int:
        """Return the length with introns."""
        return UTR_5 + sum(EXON_CDS) + sum(INTRONS) + UTR_3

    @property
    def end(self) -> int:
        """Return the last position."""
        return self.start + self.length - 1

    def place(self, offset: int) -> int:
        """Turn an offset in the direction of the gene into a position."""
        return self.start + offset if self.strand == "+" else self.end - offset

    def exon_offsets(self) -> list[tuple[int, int]]:
        """Return first and last offset of each exon, in the direction of the gene."""
        sizes = (EXON_CDS[0] + UTR_5, EXON_CDS[1], EXON_CDS[2] + UTR_3)
        offsets, at = [], 0
        for size, gap in zip(sizes, (*INTRONS, 0), strict=True):
            offsets.append((at, at + size - 1))
            at += size + gap
        return offsets

    def coding_offset(self, index: int) -> int:
        """Return the offset of a letter of the CDS, which counts from 0."""
        offset = UTR_5 + index
        for border, gap in zip(
            (EXON_CDS[0], EXON_CDS[0] + EXON_CDS[1]), INTRONS, strict=True
        ):
            offset += gap if index >= border else 0
        return offset

    def coding_place(self, codon: int, letter: int) -> int:
        """Return the position of a letter of a codon. Both count from 0."""
        return self.place(self.coding_offset(codon * 3 + letter))

    def intron_place(self, offset: int) -> int:
        """Return the position of a letter of the first intron, from 0."""
        return self.place(UTR_5 + EXON_CDS[0] + offset)


GENES = (
    Gene(1, "chr21", 3_001, "+"),
    Gene(2, "chr21", 6_001, "-"),
    Gene(3, "chrX", 2_001, "+"),
)


def random_letters(rng: random.Random, count: int) -> str:
    """Return made-up DNA. `random()` is the one call with a fixed sequence."""
    return "".join("ACGT"[int(rng.random() * 4)] for _ in range(count))


def gene_letters(rng: random.Random) -> str:
    """Return the letters of one gene, in the direction of the gene."""
    codons = [SENSE[int(rng.random() * len(SENSE))] for _ in range(CODON_COUNT)]
    for index, codon in FIXED_CODONS.items():
        codons[index] = codon
    coding = "".join(codons)
    introns = ["GT" + random_letters(rng, size - 4) + "AG" for size in INTRONS]
    first = introns[0]
    after = INTRON_MARK + len(INTRON_LETTERS)
    introns[0] = first[:INTRON_MARK] + INTRON_LETTERS + first[after:]
    border = EXON_CDS[0] + EXON_CDS[1]
    return (
        random_letters(rng, UTR_5)
        + coding[: EXON_CDS[0]]
        + introns[0]
        + coding[EXON_CDS[0] : border]
        + introns[1]
        + coding[border:]
        + random_letters(rng, UTR_3)
    )


def make_reference(
    rng: random.Random, fixed: dict[str, dict[int, str]]
) -> dict[str, str]:
    """Return the letters of each contig.

    Args:
        rng: Source of made-up letters.
        fixed: Letters that must stand at a position, by contig and position.
    """
    contigs = {name: random_letters(rng, size) for name, size in LENGTHS.items()}
    pieces = {name: dict(fixed.get(name, {})) for name in LENGTHS}
    for gene in GENES:
        letters = gene_letters(rng)
        on_contig = letters if gene.strand == "+" else reverse_complement(letters)
        pieces[gene.chrom][gene.start] = on_contig
    for name, parts in pieces.items():
        for position, letters in parts.items():
            before = contigs[name][: position - 1]
            after = contigs[name][position - 1 + len(letters) :]
            contigs[name] = before + letters + after
    return contigs


def fasta(contigs: dict[str, str]) -> tuple[str, str]:
    """Return the FASTA text and its index."""
    text, index = "", ""
    for name, letters in contigs.items():
        text += f">{name}\n"
        index += f"{name}\t{len(letters)}\t{len(text)}\t{LINE}\t{LINE + 1}\n"
        for start in range(0, len(letters), LINE):
            text += letters[start : start + LINE] + "\n"
    return text, index


def gff3() -> str:
    """Return the gene file in the form of Ensembl: contig names without `chr`."""
    lines = ["##gff-version 3", "#!genome-build MADE-UP"]
    for name, size in LENGTHS.items():
        lines.append(f"##sequence-region   {name[3:]} 1 {size}")
    for gene in GENES:
        lines.extend(_gene_lines(gene))
        lines.append("###")
    return "\n".join(lines) + "\n"


def _gene_lines(gene: Gene) -> list[str]:
    def line(kind: str, first: int, last: int, phase: str, facts: str) -> str:
        low, high = sorted((gene.place(first), gene.place(last)))
        head = f"{gene.chrom[3:]}\tmade_up\t{kind}\t{low}\t{high}\t."
        return f"{head}\t{gene.strand}\t{phase}\t{facts}"

    parent = f"Parent=transcript:{gene.id('T')}"
    tags = "tag=gencode_basic,Ensembl_canonical,MANE_Select"
    last_offset = gene.length - 1
    lines = [
        line(
            "gene",
            0,
            last_offset,
            ".",
            f"ID=gene:{gene.id('G')};Name={gene.symbol};biotype=protein_coding;"
            f"gene_id={gene.id('G')};version=1",
        ),
        line(
            "mRNA",
            0,
            last_offset,
            ".",
            f"ID=transcript:{gene.id('T')};Parent=gene:{gene.id('G')};"
            f"Name={gene.symbol}-201;biotype=protein_coding;{tags};"
            f"transcript_id={gene.id('T')};version=1",
        ),
    ]
    coded = 0
    exons = gene.exon_offsets()
    for rank, (first, last) in enumerate(exons, start=1):
        exon = f"ENSE{90_000_000_000 + gene.number * 10 + rank:011d}"
        names = f"Name={exon};exon_id={exon};rank={rank};version=1"
        lines.append(line("exon", first, last, ".", f"{parent};{names}"))
        start = first + (UTR_5 if rank == 1 else 0)
        stop = last - (UTR_3 if rank == len(exons) else 0)
        if start > first:
            lines.append(line("five_prime_UTR", first, start - 1, ".", parent))
        protein = f"ID=CDS:{gene.id('P')};{parent};protein_id={gene.id('P')};version=1"
        lines.append(line("CDS", start, stop, str(-coded % 3), protein))
        coded += stop - start + 1
        if stop < last:
            lines.append(line("three_prime_UTR", stop + 1, last, ".", parent))
    return lines


def near_genes(chrom: str, position: int) -> dict[str, str]:
    """Return the effect on each gene that lies near a change outside of all genes."""
    effects = {}
    for gene in GENES:
        if gene.chrom != chrom:
            continue
        before = gene.start - position
        after = position - gene.end
        if 0 < before <= NEAR_GENE:
            side = "upstream" if gene.strand == "+" else "downstream"
        elif 0 < after <= NEAR_GENE:
            side = "downstream" if gene.strand == "+" else "upstream"
        else:
            continue
        effects[gene.symbol] = f"{side}_gene_variant"
    return effects
